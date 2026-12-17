"""Explicit build-time model provisioning; no user model download is required."""
import argparse
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser();parser.add_argument('directory',type=Path);args=parser.parse_args()
    import sys
    sys.path.insert(0,str(ROOT))
    from src.ocr.paddle_adapter import PaddleOcrAdapter
    PaddleOcrAdapter(model_root=args.directory).load()
    for name in ('det_ch_ppocrv4','rec_ch_ppocrv4','cls_ch_mobile_v2'):
        if not (args.directory/name/'inference.pdmodel').is_file():raise RuntimeError('OCR model provisioning incomplete: '+name)
    print('OCR models prepared for offline packaging.')


if __name__=='__main__':main()
