FROM python:3.11-slim

RUN useradd -m -u 1000 appuser

WORKDIR /app
RUN pip install --no-cache-dir grpcio grpcio-tools

COPY storage_node.py storage_pb2.py storage_pb2_grpc.py ./

RUN mkdir -p /app/data && chown -R 1000:1000 /app

USER 1000
CMD ["python", "storage_node.py"]