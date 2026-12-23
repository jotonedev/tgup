# tgup

![PyPI - Python Version](https://img.shields.io/pypi/pyversions/tgup?link=https%3A%2F%2Fpypi.org%2Fproject%2Ftgup%2F)
![PyPI - Status](https://img.shields.io/pypi/status/tgup?link=https%3A%2F%2Fpypi.org%2Fproject%2Ftgup%2F)
![PyPI - Version](https://img.shields.io/pypi/v/tgup?link=https%3A%2F%2Fpypi.org%2Fproject%2Ftgup%2F)

Upload files to Telegram using your account.

This project is partially based on [telegram-upload](https://github.com/Nekmo/telegram-upload) by [Nekmo](https://github.com/Nekmo),
it was recreated because the original project seems abandoned.

[PyPI page](https://pypi.org/project/tgup/)

## Installation

With uv:
```bash
uvx tgup
```

With pipx:
```bash
pipx install tgup
```

With pip:
```bash
pip install tgup
```

## Usage

To use this program you need an Telegram account and your **App api_id & api_hash** (get it in
[my.telegram.org](https://my.telegram.org)). The first time you use tgup it requests your
**telephone number**, **api_id** and **api_hash**. Bot tokens can not be used with this program (bot uploads are limited to
50MB).

To send files:
```bash
tgup dir1/ file1 dir2/abc/
```
It will send the files to your personal chat by default.

To send files to a specific channel, chat or user:
```bash
tgup --to <channel_username> dir1/ file1
tgup --to <chat_id> dir1/ file1
tgup --to <user_username> dir1/ file1
```

To control concurrent file uploads (default is up to 4 files concurrently, capped by available upload blocks):
```bash
tgup --concurrency 4 dir1/
```
Note: Concurrent mode (`--concurrency > 1`) does not guarantee destination chat message order across files. If message order matters, use `--concurrency 1` for strict sequential uploads:
```bash
tgup --concurrency 1 dir1/
```

To see all the options, run: `tgup --help`

## Acknowledgements

- Based on [telegram-upload](https://github.com/Nekmo/telegram-upload)

## License

This project is released under the [GPL 3.0 or later](LICENSE) license.
