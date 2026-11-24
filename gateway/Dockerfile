FROM python:3.11-slim

RUN useradd -m -u 1000 appuser

WORKDIR /app
RUN pip install --no-cache-dir grpcio grpcio-tools PyJWT

COPY gateway.py storage_pb2.py storage_pb2_grpc.py ./

RUN mkdir -p /app/certs /app/logs && chown -R 1000:1000 /app

USER 1000
EXPOSE 50051

CMD ["python", "gateway.py"]