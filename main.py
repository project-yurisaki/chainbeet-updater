import argparse
from pathlib import Path

from updater import check_update, do_update


def main() -> int:
    parser = argparse.ArgumentParser(
        description='Check for and install ChainBeeT asset updates.'
    )
    parser.add_argument(
        '-d',
        '--directory',
        default='assets',
        help='Directory where updated assets are stored (default: assets).',
    )
    parser.add_argument(
        '--session-file', type=Path,
        help='Captured asset-session JSON used for protected CDN downloads.',
    )
    args = parser.parse_args()
    target_directory = Path(args.directory)

    try:
        needs_update = check_update(target_directory)
    except Exception as error:
        print(f'Unable to check for updates: {error}')
        return 1
    if not needs_update:
        print('Assets are already up to date.')
        return 0

    print(f'Updating assets in {target_directory}...')
    if do_update(target_directory, session_file=args.session_file):
        print('Update completed successfully.')
        return 0

    print('Update failed.')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
