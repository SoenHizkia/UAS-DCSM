> **AI Disclosure:**  
> Gambar topologi arsitektur pada proyek ini dibuat dengan bantuan AI.  
> **Link Prompt / Generasi AI:** `https://share.gemini.google/xspGtkn4a3RQ`

---

# Secure Distributed File Storage di Cluster Multi-Node K3s

Implementasi sistem penyimpanan objek terdistribusi berbasis microservices di atas cluster **K3s multi-node** dengan keamanan *cloud-native* berlapis: mTLS *end-to-end*, autentikasi JWT, kontrol akses Bell-LaPadula (*No Read Up*), validasi integritas SHA-256, RBAC *Least Privilege*, NetworkPolicy *default-deny*, dan *container hardening*.

## Anggota Kelompok
* **Soen Hizkia** – 160424017
* **R. Matteo Darren Putranto** – 160424182
* **Samuel Jose Fernando** – 160424135
* **Kenny Andrew Limandjaja** – 160424068

---

## Arsitektur & Topologi Multi-Node K3s

Cluster dibangun menggunakan K3s pada 3 mesin terpisah (*multisite*) di dalam namespace terisolasi `dcsm`. Penempatan workload dikendalikan secara deterministik menggunakan label node dan `nodeSelector`:

| Identitas Node | Peran | Label Node | Komponen & Workload | Penyimpanan & Port |
| :--- | :--- | :--- | :--- | :--- |
| **node-3** (Laptop 1) | Control Plane (K3s Server) & Ingress Edge | `role=gateway` | Traefik Ingress Controller & Deployment `api-gateway` (1 replica) | Eksternal TCP `443` (TLS Passthrough), Internal gRPC `50051` |
| **node-1** (Laptop 2) | Worker Node (Primary Storage) | `role=primary` | StatefulSet `primary-storage` (1 replica) | PVC `primary-pvc` (1Gi `local-path`) di `/app/data`; gRPC `50052` |
| **node-2** (Laptop 3) | Worker Node (Backup Storage) | `role=backup` | StatefulSet `backup-storage` (1 replica) | PVC `backup-pvc` (1Gi `local-path`) di `/app/data`; gRPC `50053` |

---

## Alur Proses Utama (Upload, Download, & Failover)

Interaksi antar-komponen menggunakan gRPC di atas HTTP/2 dengan pesan biner Protobuf (`storage.proto`):

1. **Koneksi & mTLS:** Client mengirim request menggunakan `client.crt` & `client.key` yang ditandatangani CA internal. Traefik meneruskan TCP terenkripsi (*TLS Passthrough*) ke `api-gateway-svc:50051`, lalu Gateway memverifikasi sertifikat klien terhadap `ca.crt`.
2. **Autentikasi JWT:** Gateway memverifikasi tanda tangan HS256 dan masa berlaku token JWT menggunakan `JWT_SECRET` dari Kubernetes Secret. Token tidak valid langsung dicatat sebagai `DENY`.
3. **Alur Upload:** Gateway meneruskan payload ke `primary-storage-svc:50052`. Primary menghitung ulang hash SHA-256 payload, lalu memanggil RPC `Replicate` ke `backup-storage-svc:50053` secara sinkron. Setelah Backup mengirim ACK, Primary menyimpan `<file_id>.bin` dan memperbarui `metadata.json` secara atomik.
4. **Alur Download & Bell-LaPadula:** Primary memvalidasi integritas disk dengan membandingkan hash SHA-256 berkas `.bin` terhadap `metadata.json`. Setelah berkas diterima, Gateway mengevaluasi kebijakan *No Read Up* (`user_label >= file_label`). Jika tidak memenuhi syarat, akses ditolak (`DENY`).
5. **Failover Otomatis:** Jika panggilan RPC ke Primary mengalami *timeout* (3 detik) atau *unavailable*, Gateway otomatis mengalihkan permintaan baca ke `backup-storage-svc:50053` dan mencatat `source_backup` pada audit log.

---

## Desain Kontrol Keamanan & Threat Model (STRIDE)

### Kontrol Keamanan Cloud-Native
* **Identitas & RBAC (`rbac.yaml`):** ServiceAccount terpisah (`sa-gateway`, `sa-primary`, `sa-backup`). Hanya `sa-gateway` yang memiliki `gateway-minimal-role` (izin baca *endpoints*). Pod penyimpanan tidak diberi izin API Kubernetes sama sekali.
* **Segmentasi Jaringan (`network-policies.yaml`):** Kebijakan `default-deny-all` memblokir seluruh trafik Ingress & Egress, dengan pengecualian eksplisit hanya untuk: DNS port 53 ke `kube-system`, Traefik → Gateway (`50051`), Gateway → Primary (`50052`) & Backup (`50053`), serta Primary → Backup (`50053`).
* **Manajemen Secret:** Sertifikat TLS (`gateway-tls-secret`) di-mount *read-only* ke `/app/certs` dan `JWT_SECRET` (`gateway-jwt-secret`) disuntikkan via `secretKeyRef`. Tidak ada file `.env` maupun kredensial *hardcoded* di image/YAML.
* **Container Hardening:** Berbasis `python:3.11-slim`, user non-root `appuser` (`UID 1000`), `runAsNonRoot: true`, `readOnlyRootFilesystem: true`, `allowPrivilegeEscalation: false`, `capabilities.drop: ["ALL"]`, serta pembatasan kuota CPU/Memori (`100m–500m`, `128Mi–256Mi`).
* **Observability & Audit:** Audit log JSON terstruktur (`timestamp`, `user`, `action`, `target`, `decision`, `reason`) dicatat ke `stdout` dan `/app/logs/audit.json`.

### Ringkasan Threat Model (STRIDE)
| Ancaman | Skenario | Mitigasi |
| :--- | :--- | :--- |
| **Spoofing** | Klien tidak sah mencoba terhubung atau memalsukan identitas pengguna. | Validasi mTLS (`require_client_auth=True`) + verifikasi tanda tangan JWT. |
| **Tampering** | Modifikasi ilegal berkas `.bin` langsung di disk node penyimpanan. | Validasi ulang hash SHA-256 pada setiap operasi Fetch + pemulihan dari `backup-storage-0`. |
| **Repudiation** | Pengguna menyangkal telah mengakses atau mencoba membocorkan berkas rahasia. | Audit Log JSON terstruktur dengan timestamp UTC, identitas user, target, dan keputusan (`ALLOW`/`DENY`). |
| **Information Disclosure** | User `PUBLIC` mencoba mengunduh berkas `SECRET`, atau pod membaca Kubernetes Secret. | Penegakan model Bell-LaPadula (*No Read Up*) + pembatasan RBAC. |
| **Denial of Service** | Kegagalan node Primary atau lonjakan konsumsi CPU/Memori. | Replikasi sinkron ke Backup dengan *read fallback* otomatis + `resources.limits` pada Pod. |
| **Elevation of Privilege** | Eksploitasi untuk mendapatkan akses root atau bergerak lateral ke pod penyimpanan. | Non-root UID 1000, `readOnlyRootFilesystem: true`, `capabilities.drop: ["ALL"]`, & `NetworkPolicy`. |

---

## Panduan Instalasi & Deployment

### Tahap 1: Setup Cluster K3s Multi-Node
1. **Install K3s Server di Node 3** dan ambil `node-token`:
   ```bash
   curl -sfL https://get.k3s.io | sh -s - --node-name node-3 --write-kubeconfig-mode 644
   sudo cat /var/lib/rancher/k3s/server/node-token
   ```
2. **Install K3s Agent di Node 1 dan Node 2** (ganti `<IP_SERVER>` dan `<NODE_TOKEN>`):
   ```bash
   # Di Node 1
   curl -sfL https://get.k3s.io | K3S_URL=https://<IP_SERVER>:6443 K3S_TOKEN=<NODE_TOKEN> sh -s - --node-name node-1

   # Di Node 2
   curl -sfL https://get.k3s.io | K3S_URL=https://<IP_SERVER>:6443 K3S_TOKEN=<NODE_TOKEN> sh -s - --node-name node-2
   ```
3. **Verifikasi & Pelabelan Node** (jalankan di Node 3):
   ```bash
   kubectl get nodes -o wide
   kubectl label nodes node-3 role=gateway
   kubectl label nodes node-1 role=primary
   kubectl label nodes node-2 role=backup
   ```

### Tahap 2: Build Image Docker Hardened & Distribusi ke K3s
1. **Build & Export Image:**
   ```bash
   docker build -t dcsm-gateway:v1 .
   docker build -t dcsm-storage:v1 .

   docker save dcsm-gateway:v1 -o gateway.tar
   docker save dcsm-storage:v1 -o storage.tar
   ```
2. **Import Image ke Containerd K3s masing-masing node:**
   ```bash
   # Salin gateway.tar ke Node 3, lalu jalankan:
   sudo k3s ctr images import gateway.tar

   # Salin storage.tar ke Node 1 dan Node 2, lalu di masing-masing node jalankan:
   sudo k3s ctr images import storage.tar
   ```

### Tahap 3: Namespace, Secret, dan RBAC
```bash
# Buat Namespace
kubectl create namespace dcsm

# Buat Secret mTLS dari folder certs/
kubectl create secret generic gateway-tls-secret \
  --from-file=server.key=certs/server.key \
  --from-file=server.crt=certs/server.crt \
  --from-file=ca.crt=certs/ca.crt -n dcsm

# Buat Secret JWT
kubectl create secret generic gateway-jwt-secret \
  --from-literal=JWT_SECRET="<ISI_JWT_SECRET_KAMU>" -n dcsm

# Terapkan ServiceAccount & RBAC
kubectl apply -f rbac.yaml
```

### Tahap 4: Deploy Microservices & NetworkPolicy
```bash
kubectl apply -f backup-storage.yaml
kubectl apply -f primary-storage.yaml
kubectl apply -f api-gateway.yaml
kubectl apply -f network-policies.yaml

# Pastikan seluruh Pod Running (1/1) dan tersebar sesuai node-nya
kubectl get pods -n dcsm -o wide
```

---

## Skenario Pengujian

1. **TC-01 — Bukti Multisite & Distribusi Node:**
   ```bash
   kubectl get nodes -o wide
   kubectl get pods -n dcsm -o wide
   ```
2. **TC-02 — Upload Otentik & Replikasi Sinkron:**
   ```bash
   echo "Dokumen Uji K3s" > uji_k3s.txt
   python client.py upload uji_k3s.txt --doc_label CONFIDENTIAL --user alice --user_label CONFIDENTIAL
   ```
3. **TC-03 — Kontrol Akses Bell-LaPadula (*No Read Up*):**
   ```bash
   python client.py download <FILE_ID> --user bob --user_label PUBLIC
   ```
4. **TC-04 — Uji Keamanan mTLS (Tanpa Sertifikat Valid):**
   ```bash
   python client.py download <FILE_ID> --user alice --user_label PUBLIC
   ```
5. **TC-05 — Uji RBAC *Least Privilege*:**
   ```bash
   kubectl auth can-i get secrets --as=system:serviceaccount:dcsm:sa-primary -n dcsm
   kubectl auth can-i delete pods --as=system:serviceaccount:dcsm:sa-gateway -n dcsm
   ```
6. **TC-06 — Uji Isolasi NetworkPolicy Lintas-Node:**
   ```bash
   kubectl run attacker --rm -it --image=busybox -n dcsm -- nc -zv -w 3 primary-storage-svc 50052
   ```
7. **TC-07 — Uji Audit Kredensial dalam Image & Manifest:**
   ```bash
   grep -rn "<ISI_JWT_SECRET_KAMU>" *.yaml Dockerfile*
   docker run --rm --entrypoint ls dcsm-gateway:v1 -la /app/certs
   ```
8. **TC-08 — Uji Ketahanan Failover Primary → Backup:**
   ```bash
   kubectl scale statefulset primary-storage --replicas=0 -n dcsm
   python client.py download <FILE_ID> --user hizkia --user_label CONFIDENTIAL
   kubectl scale statefulset primary-storage --replicas=1 -n dcsm
   ```

---

## Simulasi Insiden & Recovery (Tampering / `SHA256_MISMATCH`)

### 1. Trigger Insiden
Modifikasi ilegal berkas objek biner di `primary-storage-0` tanpa memperbarui `metadata.json`:
```bash
kubectl exec -it primary-storage-0 -n dcsm -- sh -c "echo 'TAMPERED_DATA' >> /app/data/objects/<FILE_ID>.bin"
```

### 2. Deteksi & Bukti Observability
```bash
python client.py download <FILE_ID> --user alice --user_label CONFIDENTIAL
kubectl logs -n dcsm deploy/api-gateway --tail=10
kubectl logs -n dcsm primary-storage-0 --tail=10
kubectl get events -n dcsm --sort-by='.lastTimestamp'
```
* **Hasil Deteksi:** Client menerima `CORRUPT DATA: Data on disk tampered`, log `primary-storage-0` mencatat `"alert": "SHA256_MISMATCH"`, dan audit log `api-gateway` (`/app/logs/audit.json`) mencatat `"decision": "DENY"`.

### 3. Containment & Recovery
```bash
# 1. Hapus objek korup di Primary
kubectl exec -it primary-storage-0 -n dcsm -- rm /app/data/objects/<FILE_ID>.bin

# 2. Salin objek bersih dari Backup (Node 2) ke Primary (Node 1)
kubectl cp dcsm/backup-storage-0:/app/data/objects/<FILE_ID>.bin ./clean_file.bin
kubectl cp ./clean_file.bin dcsm/primary-storage-0:/app/data/objects/<FILE_ID>.bin
rm -f ./clean_file.bin

# 3. Verifikasi pemulihan layanan
python client.py download <FILE_ID> --user alice --user_label CONFIDENTIAL
```

---

## Referensi & Sumber

* **K3s Storage & Local Path Provisioner:** https://docs.k3s.io/add-ons/storage
* **K3s Networking Services:** https://docs.k3s.io/networking/networking-services
* **Traefik IngressRouteTCP CRD:** https://doc.traefik.io/traefik/reference/routing-configuration/kubernetes/crd/tcp/ingressroutetcp/
* **Traefik TCP TLS Configuration (Passthrough):** https://doc.traefik.io/traefik/reference/routing-configuration/tcp/tls/
* **HTTPS on Kubernetes Using Traefik Proxy:** https://traefik.io/blog/https-on-kubernetes-using-traefik-proxy
