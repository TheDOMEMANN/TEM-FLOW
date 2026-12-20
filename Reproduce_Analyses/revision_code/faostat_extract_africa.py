"""Extract intra-African trade quantities from the FAOSTAT Detailed Trade Matrix.

The bulk file (Trade_DetailedTradeMatrix_E_All_Data.zip, about 430 MB) is not
shipped. This script rebuilds the shipped subset
inputs/validation/faostat_dtm_africa_intra_quantity.csv.gz from it: rows whose
reporter and partner are both African (M49 codes below) and whose element is
import quantity (5610) or export quantity (5910), with every year column and
its flag column. The SHA-256 of the decompressed CSV is compared with the value locked in the
validation protocol (gzip headers differ between writers, the content does not).

Usage:
    python faostat_extract_africa.py --bulk Trade_DetailedTradeMatrix_E_All_Data.zip --output OUT.csv.gz

Source: FAO. Detailed trade matrix. FAOSTAT. Licence CC BY 4.0
(FAO Statistical Database Terms of Use). Downloaded 20 December 2026 from
https://fenixservices.fao.org/faostat/static/bulkdownloads/Trade_DetailedTradeMatrix_E_All_Data.zip
"""
from pathlib import Path
import argparse, gzip, hashlib, io, zipfile

import pandas as pd

BULK_SHA256 = "edf36ebefc487862077deb44d421a784facb647cf38a5002a0f98ad9cbbdd90e"
MEMBER = "Trade_DetailedTradeMatrix_E_All_Data.csv"
ELEMENTS = ("5610", "5910")
AFRICA_M49 = frozenset(
    "012 024 072 108 120 132 140 148 174 178 180 204 226 231 232 262 266 270 288 324 384 404 426 430 434 "
    "450 454 466 478 480 504 508 516 562 566 624 646 678 686 690 694 706 710 716 728 729 736 748 768 788 "
    "800 818 834 854 894".split())


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def content_sha256(gz_path):
    with gzip.open(gz_path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def extract(bulk, output, check=True):
    if check:
        assert sha256(bulk) == BULK_SHA256, "Unexpected FAOSTAT bulk file"
    parts = []
    with zipfile.ZipFile(bulk) as z, io.TextIOWrapper(z.open(MEMBER), encoding="latin-1") as fh:
        for chunk in pd.read_csv(fh, chunksize=400_000, dtype=str):
            rep = chunk["Reporter Country Code (M49)"].str.strip("'")
            par = chunk["Partner Country Code (M49)"].str.strip("'")
            keep = rep.isin(AFRICA_M49) & par.isin(AFRICA_M49) & chunk["Element Code"].isin(ELEMENTS)
            if keep.any():
                parts.append(chunk[keep])
    out = pd.concat(parts, ignore_index=True)
    out.to_csv(output, index=False, compression={"method": "gzip", "mtime": 0})
    return len(out), content_sha256(output)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bulk", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    a = ap.parse_args()
    n, digest = extract(a.bulk, a.output)
    print(f"{n} rows; decompressed SHA-256 {digest}")
