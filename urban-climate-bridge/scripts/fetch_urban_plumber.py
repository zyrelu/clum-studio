"""Fetch official Urban-PLUMBER data with archive or entry-level verification."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import urllib.request
import zipfile

RECORD = 'https://zenodo.org/api/records/7104984'


class RemoteZip(io.RawIOBase):
    """Seekable HTTP range reader. Fail closed if a server ignores Range."""
    def __init__(self, url, size):
        self.url, self.size, self.pos = url, size, 0

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = offset + (0 if whence == 0 else self.pos if whence == 1 else self.size)
        if self.pos < 0:
            raise ValueError('Negative seek')
        return self.pos

    def read(self, size=-1):
        end = self.size if size < 0 else min(self.size, self.pos + size)
        if end <= self.pos:
            return b''
        req = urllib.request.Request(self.url, headers={'Range': f'bytes={self.pos}-{end-1}'})
        with urllib.request.urlopen(req, timeout=120) as r:
            expected = f'bytes {self.pos}-{end-1}/{self.size}'
            if r.status != 206 or r.headers.get('Content-Range') != expected:
                raise RuntimeError('Server did not honor exact HTTP range')
            data = r.read()
        if len(data) != end - self.pos:
            raise IOError('Truncated HTTP range')
        self.pos = end
        return data


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--destination', type=Path, required=True)
    p.add_argument('--product', choices=['obs', 'selected', 'full', 'index'], default='obs')
    p.add_argument('--sites', nargs='+', default=['UK-KingsCollege', 'KR-Jungnang', 'US-WestPhoenix'])
    a = p.parse_args()
    a.destination.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(RECORD, timeout=90) as r:
        record = json.load(r)
    (a.destination / 'record.json').write_text(json.dumps(record, indent=2))
    name = 'Urban-PLUMBER_obs_only_v1.zip' if a.product == 'obs' else 'Urban-PLUMBER_FullCollection_v1.zip'
    meta = next(f for f in record['files'] if f['key'] == name)
    if a.product in ('selected', 'index'):
        archive = RemoteZip(meta['links']['self'], meta['size'])
    else:
        archive = a.destination / name
        if not archive.exists() or hashlib.md5(archive.read_bytes()).hexdigest() != meta['checksum'].split(':')[1]:
            tmp = archive.with_suffix('.part')
            with urllib.request.urlopen(meta['links']['self'], timeout=120) as r, tmp.open('wb') as w:
                while chunk := r.read(1024 * 1024):
                    w.write(chunk)
            if 'md5:' + hashlib.md5(tmp.read_bytes()).hexdigest() != meta['checksum']:
                raise IOError('Official archive checksum mismatch')
            tmp.replace(archive)
    extracted = []
    with zipfile.ZipFile(archive) as z:
        (a.destination / (name + '.index.json')).write_text(json.dumps([
            {'name': i.filename, 'bytes': i.file_size, 'compressed': i.compress_size, 'crc32': i.CRC}
            for i in z.infolist()], indent=2))
        if a.product == 'index':
            return
        for i in z.infolist():
            if i.is_dir():
                continue
            if a.product == 'selected' and not (
                any(site in i.filename for site in a.sites)
                and (i.filename.endswith(('.csv', '.md'))
                     or i.filename.endswith('_metforcing_v1.nc')
                     or i.filename.endswith('_clean_observations_v1.nc'))
                and not '/plots/' in i.filename
            ):
                continue
            dest = (a.destination / i.filename).resolve()
            if not dest.is_relative_to(a.destination.resolve()):
                raise ValueError('Unsafe ZIP path')
            dest.parent.mkdir(parents=True, exist_ok=True)
            # zipfile verifies each entry's CRC on complete read.
            data = z.read(i)
            dest.write_bytes(data)
            extracted.append({'path': i.filename, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)})
            print(i.filename, len(data), flush=True)
    (a.destination / f'manifest_{a.product}.json').write_text(json.dumps({
        'source': RECORD, 'official_archive_checksum': meta['checksum'],
        'archive_checksum_verified': a.product in ('obs', 'full'),
        'entry_crc_verified': True, 'files': extracted,
    }, indent=2))


if __name__ == '__main__':
    main()
