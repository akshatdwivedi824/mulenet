# Spark 3.5.5 (local mode) with the S3A connector, for the MuleNet ETL.
# PySpark 3.5.5 bundles Hadoop 3.3.4, so hadoop-aws must be 3.3.4 and the AWS SDK
# bundle must be the one Hadoop 3.3.4 was built against (1.12.262).
FROM python:3.11-slim-bookworm

RUN apt-get update \
 && apt-get install -y --no-install-recommends openjdk-17-jre-headless procps curl \
 && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir pyspark==3.5.5 boto3==1.44.20

RUN JARS=$(python -c "import pyspark, os; print(os.path.join(os.path.dirname(pyspark.__file__), 'jars'))") \
 && curl -fsSL -o $JARS/hadoop-aws-3.3.4.jar \
      https://repo1.maven.org/maven2/org/apache/hadoop/hadoop-aws/3.3.4/hadoop-aws-3.3.4.jar \
 && curl -fsSL -o $JARS/aws-java-sdk-bundle-1.12.262.jar \
      https://repo1.maven.org/maven2/com/amazonaws/aws-java-sdk-bundle/1.12.262/aws-java-sdk-bundle-1.12.262.jar

ENV PYTHONUNBUFFERED=1 \
    PYSPARK_PYTHON=python
WORKDIR /work
