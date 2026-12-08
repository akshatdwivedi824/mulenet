output "bucket" {
  value = aws_s3_bucket.lake.bucket
}

output "ingest_function" {
  value = aws_lambda_function.ingest.function_name
}

output "ingest_role_arn" {
  value = aws_iam_role.ingest.arn
}

output "region" {
  value = var.region
}
