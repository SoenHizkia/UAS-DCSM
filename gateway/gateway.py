import grpc
import storage_pb2
import storage_pb2_grpc
import jwt
from concurrent import futures
import json
from datetime import datetime, timezone
import os

# Baca dari Kubernetes Secret (via env), fallback ke default jika lokal
JWT_SECRET = os.environ.get("JWT_SECRET", "rahasia_super_aman")
PRIMARY_HOST = os.environ.get("PRIMARY_HOST", "primary-storage-svc.dcsm.svc.cluster.local:50052")
BACKUP_HOST = os.environ.get("BACKUP_HOST", "backup-storage-svc.dcsm.svc.cluster.local:50053")
AUDIT_LOG_PATH = os.environ.get("AUDIT_LOG_PATH", "/app/logs/audit.json")

LEVEL = {"PUBLIC": 0, "CONFIDENTIAL": 1, "SECRET": 2}

def can_read(user_label, file_label):
    # Bell-LaPadula: No Read Up
    return LEVEL.get(user_label, 0) >= LEVEL.get(file_label, 0)

def write_audit(action, user, target, decision, reason):
    log = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "user": user,
        "action": action,
        "target": target,
        "decision": decision,
        "reason": reason
    }
    json_line = json.dumps(log)
    try:
        os.makedirs(os.path.dirname(AUDIT_LOG_PATH), exist_ok=True)
        with open(AUDIT_LOG_PATH, "a") as f:
            f.write(json_line + "\n")
    except OSError:
        pass
    # Cetak JSON murni ke stdout agar mudah di-parse dari kubectl logs
    print(json_line, flush=True)

class FileGatewayServicer(storage_pb2_grpc.FileGatewayServicer):
    def __init__(self, primary_channel, backup_channel):
        self.primary_stub = storage_pb2_grpc.StorageStub(primary_channel)
        self.backup_stub = storage_pb2_grpc.StorageStub(backup_channel)

    def _verify_jwt(self, token):
        try:
            return jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
        except (jwt.ExpiredSignatureError, jwt.InvalidTokenError):
            return None

    def Upload(self, request, context):
        payload = self._verify_jwt(request.jwt)
        if not payload:
            write_audit("UPLOAD", "unknown", request.file_id, "DENY", "invalid_jwt")
            return storage_pb2.OperationReply(success=False, message="JWT Invalid/Expired")
        
        user_id = payload.get("sub")
        try:
            response = self.primary_stub.Store(request)
            write_audit("UPLOAD", user_id, request.file_id, "ALLOW" if response.success else "DENY", response.message)
            return response
        except grpc.RpcError:
            write_audit("UPLOAD", user_id, request.file_id, "DENY", "primary_storage_offline")
            return storage_pb2.OperationReply(success=False, message="Primary Storage Unavailable")

    def Download(self, request, context):
        payload = self._verify_jwt(request.jwt)
        if not payload:
            write_audit("DOWNLOAD", "unknown", request.file_id, "DENY", "invalid_jwt")
            return storage_pb2.DownloadReply(success=False, message="JWT Invalid/Expired")

        user_label = payload.get("label", "PUBLIC")
        user_id = payload.get("sub")

        try:
            response = self.primary_stub.Fetch(request, timeout=3)
            source = "primary"
        except grpc.RpcError:
            try:
                response = self.backup_stub.Fetch(request, timeout=3)
                source = "backup"
            except grpc.RpcError:
                write_audit("DOWNLOAD", user_id, request.file_id, "DENY", "all_storages_offline")
                return storage_pb2.DownloadReply(success=False, message="All Storages Offline")

        if not response.success:
            write_audit("DOWNLOAD", user_id, request.file_id, "DENY", response.message)
            return response

        if not can_read(user_label, response.security_label):
            write_audit("DOWNLOAD", user_id, request.file_id, "DENY", "bell_lapadula_no_read_up")
            return storage_pb2.DownloadReply(success=False, message="Permission Denied: Clearance level too low")

        write_audit("DOWNLOAD", user_id, request.file_id, "ALLOW", f"source_{source}")
        return response

def serve():
    key_path = os.environ.get('TLS_KEY', '/app/certs/server.key')
    crt_path = os.environ.get('TLS_CERT', '/app/certs/server.crt')
    ca_path = os.environ.get('TLS_CA', '/app/certs/ca.crt')
    
    with open(key_path, 'rb') as f: server_key = f.read()
    with open(crt_path, 'rb') as f: server_cert = f.read()
    with open(ca_path, 'rb') as f: ca_cert = f.read()
    
    server_credentials = grpc.ssl_server_credentials(
        [(server_key, server_cert)],
        root_certificates=ca_cert,
        require_client_auth=True
    )

    primary_channel = grpc.insecure_channel(PRIMARY_HOST)
    backup_channel = grpc.insecure_channel(BACKUP_HOST)

    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    storage_pb2_grpc.add_FileGatewayServicer_to_server(FileGatewayServicer(primary_channel, backup_channel), server)
    
    server.add_secure_port('[::]:50051', server_credentials)
    print(json.dumps({"event": "gateway_started", "port": 50051}), flush=True)
    server.start()
    server.wait_for_termination()

if __name__ == '__main__':
    serve()