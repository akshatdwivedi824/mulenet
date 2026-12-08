# syntax=docker/dockerfile:1
# Airflow 3.4 (standalone: scheduler, API server and DAG processor in one container)
# plus a separate Python environment for MuleNet's jobs: PySpark with the S3A
# connector, and MuleNet's model libraries. Keeping the jobs in their own venv
# means their package versions can never break Airflow's.
FROM apache/airflow:3.4.0

USER root
# Java 17 for Spark, copied whole from the official Temurin image (no apt changes to the base image)
COPY --from=eclipse-temurin:17-jre /opt/java/openjdk /opt/java/openjdk
ENV JAVA_HOME=/opt/java/openjdk
ENV PATH="${JAVA_HOME}/bin:${PATH}"
# OpenMP runtime for LightGBM (the only system package needed)
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgomp1 \
 && rm -rf /var/lib/apt/lists/*

USER airflow
ENV MULENET_VENV=/home/airflow/mulenet-venv
RUN python -m venv $MULENET_VENV \
 && $MULENET_VENV/bin/pip install --no-cache-dir \
      pyspark==3.5.5 boto3==1.44.20 "pyarrow>=15" \
      "numpy>=1.26" "pandas>=2.1" "networkx>=3.2" "scikit-learn>=1.4" "lightgbm>=4.3" "shap>=0.45"

# S3A connector matching the Hadoop 3.3.4 bundled with PySpark 3.5.5 (same as the Day 2 image).
# Downloaded with Python, not curl: the base image pins its own curl and SSL packages.
RUN $MULENET_VENV/bin/python - <<'PY'
import os, urllib.request, pyspark
jars = os.path.join(os.path.dirname(pyspark.__file__), "jars")
for url in ["https://repo1.maven.org/maven2/org/apache/hadoop/hadoop-aws/3.3.4/hadoop-aws-3.3.4.jar",
            "https://repo1.maven.org/maven2/com/amazonaws/aws-java-sdk-bundle/1.12.262/aws-java-sdk-bundle-1.12.262.jar"]:
    dest = os.path.join(jars, url.rsplit("/", 1)[1])
    urllib.request.urlretrieve(url, dest)
    print("downloaded", dest, os.path.getsize(dest), "bytes")
PY
