"""Fetch public HearthstoneJSON metadata explicitly during local setup."""
from pathlib import Path
import json
import urllib.request

ROOT=Path(__file__).resolve().parents[1]


def main():
    url='https://api.hearthstonejson.com/v1/latest/zhCN/cards.json'
    with urllib.request.urlopen(url,timeout=30) as response:
        data=response.read(32*1024*1024)
    cards=json.loads(data)
    if not isinstance(cards,list) or not cards:raise ValueError('Invalid card metadata')
    temporary=ROOT/'cards.download.tmp'
    temporary.write_bytes(data)
    temporary.replace(ROOT/'cards.json')
    print(f'Card metadata: {len(cards)} entries')


if __name__=='__main__':main()
