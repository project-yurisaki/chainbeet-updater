from pathlib import Path, PurePosixPath
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
import traceback
from urllib.parse import quote, urljoin

import requests


_base_url = 'https://d83fi0em6vlid.cloudfront.net/protected-assets/'
_manifest_name = 'chainbeet.manifest'
_hash_name = _manifest_name + '.hash'


def _remote_hash() -> str:
    response = requests.get(_base_url + _hash_name, timeout=30, allow_redirects=False)
    if response.status_code != 200:
        raise RuntimeError(f'Unable to check updates: HTTP {response.status_code}')
    value = response.text.strip().lower()
    if not re.fullmatch(r'[0-9a-f]{32}', value):
        raise ValueError('Invalid remote manifest hash')
    return value


def _session_cookie(session_file: str | Path | None) -> str:
    if session_file is None:
        raise ValueError('A captured resource session is required; use --session-file')
    data = json.loads(Path(session_file).read_text(encoding='utf-8'))
    if data.get('baseUrl') != _base_url:
        raise ValueError('The resource session is for a different CDN path')
    expires = data.get('expiresAt')
    if not isinstance(expires, (int, float)) or not time.time() < expires < float('inf'):
        raise ValueError('The resource session has expired or has an invalid expiry')
    names = (('policy', 'CloudFront-Policy'), ('signature', 'CloudFront-Signature'),
             ('keyPairId', 'CloudFront-Key-Pair-Id'))
    parts = []
    for key, name in names:
        value = data.get(key)
        if not isinstance(value, str) or not value or any(c in value for c in '\r\n;'):
            raise ValueError(f'Invalid resource session field: {key}')
        parts.append(f'{name}={value}')
    return '; '.join(parts) + '; CloudFront-Hash-Algorithm=SHA256'


def check_update(dir_path: str | Path) -> bool:
    # The hash is public; no Cookie is needed if the local assets are current.
    expected_hash = _remote_hash()
    root = Path(dir_path)
    try:
        content = (root / _manifest_name).read_bytes()
        if hashlib.md5(content).hexdigest() != expected_hash:
            return True
        manifest = json.loads(content)
        assets = manifest['assets']
        if not isinstance(assets, dict) or not assets:
            return True
        for name, info in assets.items():
            path = _asset_path(root, name)
            if hashlib.md5(path.read_bytes()).hexdigest().lower() != info['md5'].lower():
                return True
        return False
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return True


def _asset_path(root: Path, asset_name: str) -> Path:
    """Return a safe local path for a manifest asset name."""
    relative_path = PurePosixPath(asset_name)
    if (not isinstance(asset_name, str) or not asset_name or '\\' in asset_name
            or ':' in asset_name or relative_path.is_absolute()
            or '..' in relative_path.parts or relative_path.parts == ()):
        raise ValueError(f'Invalid asset path: {asset_name}')
    return root.joinpath(*relative_path.parts)


def _asset_url(package_url: str, asset_name: str) -> str:
    """Build an asset URL while preserving path separators and escaping names."""
    return urljoin(package_url.rstrip('/') + '/', quote(asset_name, safe='/'))


def _write_asset(destination: Path, content: bytes, expected_md5: str) -> None:
    """Verify content and atomically replace the destination file."""
    actual_md5 = hashlib.md5(content).hexdigest()
    if expected_md5 and actual_md5.lower() != expected_md5.lower():
        raise ValueError(
            f'MD5 mismatch for {destination}: expected {expected_md5}, got {actual_md5}'
        )

    destination.parent.mkdir(parents=True, exist_ok=True)
    temp_file_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode='wb', dir=destination.parent, delete=False
        ) as temp_file:
            temp_file.write(content)
            temp_file_path = Path(temp_file.name)
        os.replace(temp_file_path, destination)
    finally:
        if temp_file_path is not None and temp_file_path.exists():
            temp_file_path.unlink()


def _download_asset(package_url: str, asset_name: str, asset_info: dict, root: Path,
                    cookie: str) -> None:
    destination = _asset_path(root, asset_name)
    response = requests.get(_asset_url(package_url, asset_name),
                            headers={'Cookie': cookie}, timeout=60, allow_redirects=False)
    if response.status_code != 200:
        raise RuntimeError(f'Unable to download {asset_name}: HTTP {response.status_code}')

    _write_asset(
        destination,
        response.content,
        asset_info.get('md5', ''),
    )


def do_update(dir_path: str | Path, session_file: str | Path | None = None) -> bool:
    manifest_url = _base_url + _manifest_name
    root = Path(dir_path)
    root.mkdir(parents=True, exist_ok=True)

    try:
        expected_hash = _remote_hash()
        cookie = _session_cookie(session_file)
        response = requests.get(manifest_url, params={'v': expected_hash},
                                headers={'Cookie': cookie}, timeout=30,
                                allow_redirects=False)
        if response.status_code != 200:
            raise RuntimeError(f'Unable to download manifest: HTTP {response.status_code}')
        if hashlib.md5(response.content).hexdigest() != expected_hash:
            raise ValueError('Manifest MD5 does not match the public hash')
        remote_manifest = json.loads(response.content)
        assets = remote_manifest.get('assets', {})
        if not isinstance(assets, dict) or not assets:
            raise ValueError(f'Invalid {_manifest_name}')
        for asset_name, asset_info in assets.items():
            if not isinstance(asset_name, str) or not isinstance(asset_info, dict):
                raise ValueError('Invalid asset entry')
            _asset_path(root, asset_name)
            if not re.fullmatch(r'[0-9a-fA-F]{32}', asset_info.get('md5', '')):
                raise ValueError(f'Invalid asset MD5: {asset_name}')
        database = remote_manifest.get('masterDatabase', {}).get('path')
        if database not in assets:
            raise ValueError('Manifest does not contain the master database asset')

        # Like the client, override the stale packageUrl. Never send the captured
        # Cookie to a host/path supplied by the manifest or an HTTP redirect.
        with tempfile.TemporaryDirectory(prefix='.update-', dir=root) as temp_dir:
            staging = Path(temp_dir)
            for asset_name, asset_info in assets.items():
                _download_asset(_base_url, asset_name, asset_info, staging, cookie)

            # Preserve installed files before replacing anything. All downloads
            # have passed their checksums by this point.
            backup_root = root / 'backups'
            backup_root.mkdir(exist_ok=True)
            backup = Path(tempfile.mkdtemp(prefix='before-update-', dir=backup_root))
            for name in [*assets, _manifest_name, _hash_name]:
                installed = _asset_path(root, name)
                if installed.is_file():
                    destination = _asset_path(backup, name)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(installed, destination)
            for name in assets:
                destination = _asset_path(root, name)
                destination.parent.mkdir(parents=True, exist_ok=True)
                os.replace(_asset_path(staging, name), destination)

            # Preserve exact bytes so the saved manifest still matches its hash.
            _write_asset(root / _manifest_name, response.content, expected_hash)
            _write_asset(root / _hash_name, expected_hash.encode('ascii'), '')
            print(f'Installed manifest v{remote_manifest.get("version", "?")}; '
                  f'backup saved in {backup}')
    except Exception:
        traceback.print_exc()
        return False
    return True
