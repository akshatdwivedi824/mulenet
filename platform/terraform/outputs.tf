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

output "athena_workgroup" {
  value = aws_athena_workgroup.main.name
}

output "glue_databases" {
  value = [aws_glue_catalog_database.mart.name, aws_glue_catalog_database.eval.name]
}

output "analyst_policy_arn" {
  value = aws_iam_policy.analyst.arn
}
