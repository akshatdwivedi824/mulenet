# Athena + Glue Data Catalog: SQL straight over the Parquet in the lake.
# Both are on the Free plan; Athena bills only for data scanned.

resource "aws_glue_catalog_database" "mart" {
  name        = "${var.project}_mart"
  description = "MuleNet star schema over curated/ and Iceberg serving tables in warehouse/"
}

resource "aws_glue_catalog_database" "eval" {
  name        = "${var.project}_eval"
  description = "Ground-truth labels, for measuring alert quality only. Analysts have no access."
}

resource "aws_athena_workgroup" "main" {
  name          = var.project
  force_destroy = true

  configuration {
    enforce_workgroup_configuration    = true # users cannot override the limits below
    publish_cloudwatch_metrics_enabled = true
    bytes_scanned_cutoff_per_query     = var.athena_scan_limit_mb * 1024 * 1024

    engine_version {
      selected_engine_version = "Athena engine version 3"
    }

    result_configuration {
      output_location = "s3://${aws_s3_bucket.lake.bucket}/athena-results/"
      encryption_configuration {
        encryption_option = "SSE_S3"
      }
    }
  }
}

# --- Least privilege for an analyst: query the mart, never see the labels ---

data "aws_iam_policy_document" "analyst" {
  statement {
    sid       = "UseTheWorkgroup"
    actions   = ["athena:StartQueryExecution", "athena:GetQueryExecution", "athena:GetQueryResults", "athena:StopQueryExecution", "athena:GetWorkGroup"]
    resources = [aws_athena_workgroup.main.arn]
  }

  statement {
    sid     = "ReadMartCatalogOnly"
    actions = ["glue:GetDatabase", "glue:GetDatabases", "glue:GetTable", "glue:GetTables", "glue:GetPartition", "glue:GetPartitions"]
    resources = [
      "arn:aws:glue:${var.region}:${data.aws_caller_identity.me.account_id}:catalog",
      "arn:aws:glue:${var.region}:${data.aws_caller_identity.me.account_id}:database/${aws_glue_catalog_database.mart.name}",
      "arn:aws:glue:${var.region}:${data.aws_caller_identity.me.account_id}:table/${aws_glue_catalog_database.mart.name}/*",
    ]
  }

  statement {
    sid     = "ReadCuratedAndWarehouse"
    actions = ["s3:GetObject"]
    resources = [
      "${aws_s3_bucket.lake.arn}/curated/*",
      "${aws_s3_bucket.lake.arn}/warehouse/*",
    ]
  }

  statement {
    sid       = "ListThoseZones"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.lake.arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["curated/*", "warehouse/*", "athena-results/*"]
    }
  }

  statement {
    sid       = "BucketLocation"
    actions   = ["s3:GetBucketLocation"]
    resources = [aws_s3_bucket.lake.arn]
  }

  statement {
    sid       = "OwnQueryResults"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"]
    resources = ["${aws_s3_bucket.lake.arn}/athena-results/*"]
  }
}

resource "aws_iam_policy" "analyst" {
  name        = "${var.project}-athena-analyst"
  description = "Query the MuleNet mart in Athena; no access to labels/ or raw/"
  policy      = data.aws_iam_policy_document.analyst.json
}
