"""Run SQL on Athena (workgroup 'mulenet') and read results, with the bytes each query scanned."""
import time

import boto3


class Athena:
    def __init__(self, profile="mulenet", workgroup="mulenet"):
        self.session = boto3.Session(profile_name=profile)
        self.client = self.session.client("athena")
        self.workgroup = workgroup
        self.bytes_scanned = 0          # running total of data read
        self.bytes_billed = 0           # Athena bills DML queries for at least 10 MB each; DDL is free

    def run(self, sql, label="SQL"):
        """Run one statement and wait. Returns the query execution record."""
        qid = self.client.start_query_execution(QueryString=sql, WorkGroup=self.workgroup)["QueryExecutionId"]
        while True:
            q = self.client.get_query_execution(QueryExecutionId=qid)["QueryExecution"]
            state = q["Status"]["State"]
            if state == "SUCCEEDED":
                scanned = q.get("Statistics", {}).get("DataScannedInBytes", 0)
                self.bytes_scanned += scanned
                if q.get("StatementType") == "DML":
                    self.bytes_billed += max(scanned, 10 * 1024 * 1024)
                return q
            if state in ("FAILED", "CANCELLED"):
                reason = q["Status"].get("StateChangeReason", state)
                raise RuntimeError(f"{label} failed: {reason}")
            time.sleep(0.7)

    def query(self, sql, label="query"):
        """Run a SELECT; return (column names, rows as lists of strings or None, bytes scanned)."""
        q = self.run(sql, label)
        cols, rows, token, first = None, [], None, True
        while True:
            kw = {"QueryExecutionId": q["QueryExecutionId"], "MaxResults": 1000}
            if token:
                kw["NextToken"] = token
            r = self.client.get_query_results(**kw)
            cols = cols or [c["Name"] for c in r["ResultSet"]["ResultSetMetadata"]["ColumnInfo"]]
            data = r["ResultSet"]["Rows"]
            if first:                      # first row of the first page is the header
                data, first = data[1:], False
            rows += [[d.get("VarCharValue") for d in row["Data"]] for row in data]
            token = r.get("NextToken")
            if not token:
                return cols, rows, q.get("Statistics", {}).get("DataScannedInBytes", 0)

    def scalar(self, sql):
        return self.query(sql)[1][0][0]


def split_sql(text):
    """Split a .sql file into statements (no semicolons inside strings in our files)."""
    lines = [ln for ln in text.splitlines() if not ln.strip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]
