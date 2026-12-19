# ChainBeeT Updater

![Yurisaki SubProject](https://img.shields.io/badge/SubProject-Yurisaki-A5D8FF?style=for-the-badge)
![Language Python](https://img.shields.io/badge/Language-Python-blue?style=for-the-badge)

Downloads and verifies the ChainBeeT asset updates described by the remote manifest.

## Usage

> [!Note]
> Downloading protected updates needs a valid resource-session JSON captured from the running game (`baseUrl`, `expiresAt`, `policy`, `signature`, and `keyPairId`). Obtaining this session may depend on the game’s integrity and authorization checks.

Install the dependency, then run the updater:

```bash
pip install requests
python main.py --session-file path/to/asset-session.json
```

Assets are written to `assets/` by default. Use another directory when needed:

```bash
python main.py --directory path/to/assets
```
