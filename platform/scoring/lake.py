"""Tiny storage helper: the same calls work on S3 and on a local folder (for testing).

    lake = Lake.open(None, profile="mulenet")       # s3://mulenet-lake-<account>
    lake = Lake.open("/path/to/folder")             # local copy with the same layout
"""
import io
import os
from pathlib import Path


class Lake:
    @staticmethod
    def open(where=None, profile="mulenet"):
        if where and not where.startswith("s3://"):
            return LocalLake(where)
        import boto3
        session = boto3.Session(profile_name=profile)
        if where:
            bucket = where[5:].split("/")[0]
        else:
            bucket = f"mulenet-lake-{session.client('sts').get_caller_identity()['Account']}"
        return S3Lake(session, bucket)


class S3Lake(Lake):
    def __init__(self, session, bucket):
        self.session, self.bucket = session, bucket
        self.s3 = session.client("s3")
        self.uri = f"s3://{bucket}"

    def list(self, prefix):
        out = []
        for page in self.s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
            out += [(o["Key"], o["Size"]) for o in page.get("Contents", [])]
        return out

    def get(self, key):
        return self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def put(self, key, data, content_type="application/octet-stream"):
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)

    def delete_prefix(self, prefix):
        keys = [k for k, _ in self.list(prefix)]
        for i in range(0, len(keys), 1000):
            self.s3.delete_objects(Bucket=self.bucket,
                                   Delete={"Objects": [{"Key": k} for k in keys[i:i + 1000]]})


class LocalLake(Lake):
    def __init__(self, root):
        self.root = Path(root)
        self.uri = str(self.root)

    def list(self, prefix):
        base = self.root / prefix
        if base.is_file():
            return [(prefix, base.stat().st_size)]
        start = base if base.is_dir() else base.parent
        out = []
        for dirpath, _, files in os.walk(start):
            for f in files:
                p = Path(dirpath) / f
                key = p.relative_to(self.root).as_posix()
                if key.startswith(prefix):
                    out.append((key, p.stat().st_size))
        return sorted(out)

    def get(self, key):
        return (self.root / key).read_bytes()

    def put(self, key, data, content_type=None):
        p = self.root / key
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode())

    def delete_prefix(self, prefix):
        for key, _ in self.list(prefix):
            (self.root / key).unlink()


def read_parquet_prefix(lake, prefix):
    """Read every .parquet file under prefix into one DataFrame (adds dt/run_date from the folder name)."""
    import pandas as pd
    import pyarrow.parquet as pq
    frames = []
    for key, size in lake.list(prefix):
        if not key.endswith(".parquet") or size == 0:
            continue
        df = pq.read_table(io.BytesIO(lake.get(key))).to_pandas()
        for part in key.split("/"):
            if "=" in part:
                k, v = part.split("=", 1)
                if k not in df.columns:
                    df[k] = v
        frames.append(df)
    if not frames:
        raise SystemExit(f"No Parquet files under {lake.uri}/{prefix}")
    return pd.concat(frames, ignore_index=True)
