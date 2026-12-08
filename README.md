> **AI Disclosure:**  
> Gambar topologi arsitektur pada proyek ini dibuat dengan bantuan AI, Pembuatan Readme juga dibantu dengan bantuan AI.  
> **Link Prompt / Generasi AI:** `https://share.gemini.google/xspGtkn4a3RQ`
> **Link Prompt / Generasi AI:*`https://gemini.google.com/share/d/1SbWJbbh4ZnEWhGhXYrhpUOr6aWDsm6-h?usp=sharing`*

---

# Secure Distributed File Storage (DCSM) on Multi-Node K3s Cluster

Proyek ini merupakan implementasi sistem penyimpanan berkas terdistribusi yang aman (*Secure Distributed File Storage*) berbasis **gRPC (Protobuf)** dan **Python**, yang diorkestrasi pada cluster **Multi-Node K3s** terisolasi. Proyek ini disusun untuk memenuhi Ujian Akhir Semester (UAS) mata kuliah *Distributed Computing & Security Management (DCSM)* — Universitas Surabaya.

## 👥 Anggota Tim
* **Soen Hizkia** – 160424017
* **R. Matteo Darren Putranto** – 160424182
* **Samuel Jose Fernando** – 160424135
* **Kenny Andrew Limandjaja** – 160424068

---

## 🚀 Evolusi Sistem: *Secure by Design* ke *Secure in Operation*

| Aspek | UTS (Single-Node) | UAS (Multi-Node Production-Ready) |
| :--- | :--- | :--- |
| **Lingkungan** | Docker Compose pada satu mesin | Cluster K3s 3-node terisolasi (*multisite*) |
| **Keamanan** | mTLS, JWT, Bell-LaPadula, SHA-256 | + RBAC (*Least Privilege*), *Default-Deny* NetworkPolicy, Kubernetes Secret, Hardened Container |
| **Operasional** | Pengujian fungsional dasar | Audit Log JSON terstruktur, Failover otomatis, & *Incident Response Runbook* |

---

## 🏗️ Arsitektur & Topologi Multi-Node K3s

Seluruh komponen ditempatkan di dalam namespace terisolasi bernama `dcsm`. Penempatan *workload* dikendalikan secara deterministik menggunakan label node dan `nodeSelector`.

| Identitas Node | Peran | Label Node | Komponen & Workload | Penyimpanan & Port |
| :--- | :--- | :--- | :--- | :--- |
| **node-3** (Laptop 1) | Control Plane (K3s Manager) & Ingress Edge | `role=gateway` | Traefik Ingress Controller & Deployment `api-gateway` (1 replica) | Eksternal TCP `443`, Internal gRPC `50051` |
| **node-1** (Laptop 2) | Worker Node (Primary Storage) | `role=primary` | StatefulSet `primary-storage` | PVC `primary-pvc` (1 Gi `local-path`) di `/app/data`; gRPC `50052` |
| **node-2** (Laptop 3) | Worker Node (Backup Storage) | `role=backup` | StatefulSet `backup-storage` | PVC `backup-pvc` (1 Gi `local-path`) di `/app/data`; gRPC `50053` |

> **Catatan Ingress:** Akses eksternal hanya dibuka melalui Traefik `IngressRouteTCP` pada port `443` (*websecure*) dengan mode **TLS Passthrough**. Enkripsi tidak didekripsi di Traefik melainkan diteruskan utuh ke `gateway.py` agar verifikasi sertifikat klien (**mTLS**) berlangsung *end-to-end*.

---

## 🔄 Alur Proses Utama

1. **Koneksi & mTLS (`Client → Traefik → Gateway`)**: Klien mengirimkan request gRPC dengan `client.crt` & `client.key` yang ditandatangani CA internal. Gateway memverifikasi sertifikat klien terhadap `ca.crt`.
2. **Autentikasi JWT (`API Gateway`)**: Gateway memverifikasi tanda tangan HS256 dan masa berlaku token JWT menggunakan `JWT_SECRET` dari Kubernetes Secret. Token tidak valid langsung ditolak (`DENY`).
3. **Alur Upload & Replikasi Sinkron (`Gateway → Primary → Backup`)**: Primary menghitung ulang hash SHA-256 payload dan memanggil RPC `Replicate` ke `backup-storage-svc:50053` secara sinkron. Setelah Backup mengirim `ACK`, Primary menyimpan `<file_id>.bin` dan memperbarui `metadata.json` secara atomik.
4. **Alur Download & Bell-LaPadula (`Gateway → Primary / Backup`)**: Primary memvalidasi integritas disk (SHA-256 `.bin` vs `metadata.json`). Gateway kemudian mengevaluasi kebijakan **No Read Up** ($user\_label \ge file\_label$).
5. **Failover Otomatis (`Gateway → Backup`)**: Jika Primary mengalami *timeout* (3 detik) atau *unavailable*, Gateway otomatis mengalihkan permintaan baca ke `backup-storage-svc:50053` dan mencatat `source_backup` pada audit log.

---

## 🛡️ Kontrol Keamanan Cloud-Native

1. **Identitas & RBAC (`rbac.yaml`)**: Menggunakan ServiceAccount khusus (`sa-gateway`, `sa-primary`, `sa-backup`). Hanya `sa-gateway` yang memiliki izin baca `endpoints`; pod storage tidak memiliki izin API Kubernetes sama sekali.
2. **Segmentasi Jaringan (`network-policies.yaml`)**: Menerapkan kebijakan `default-deny-all` untuk semua trafik Ingress dan Egress, dengan pengecualian eksplisit hanya untuk:
   * DNS port `53` ke `kube-system`
   * Traefik → Gateway (`50051`)
   * Gateway → Primary (`50052`) & Backup (`50053`)
   * Primary → Backup (`50053`)
3. **Manajemen Secret**: Sertifikat TLS (`gateway-tls-secret`) di-mount *read-only* ke `/app/certs`, sedangkan kunci JWT (`gateway-jwt-secret`) disuntikkan via `secretKeyRef`. Tidak ada file `.env` atau kredensial di dalam image maupun YAML.
4. **Hardening Container**: Dibangun di atas `python:3.11-slim` dengan pengguna non-root `appuser` (UID `1000`), `runAsNonRoot: true`, `readOnlyRootFilesystem: true`, `allowPrivilegeEscalation: false`, `capabilities.drop: ["ALL"]`, serta pembatasan kuota CPU (`100m–500m`) dan Memori (`128Mi–256Mi`).
5. **Integritas & Kriptografi**: mTLS wajib (`require_client_auth=True`) dan verifikasi hash **SHA-256** saat unggah maupun unduh.
6. **Observability & Audit**: Logging JSON terstruktur ke `stdout` dan `/app/logs/audit.json` (`timestamp`, `user`, `action`, `target`, `decision`, `reason`).

---

## ⚠️ Threat Model (STRIDE)

| Kategori | Skenario Risiko | Mitigasi |
| :--- | :--- | :--- |
| **Spoofing** | Klien tidak sah memalsukan identitas untuk mengunduh dokumen rahasia. | Handshake mTLS wajib & verifikasi tanda tangan JWT. |
| **Tampering** | Modifikasi ilegal berkas `<file_id>.bin` langsung di disk node penyimpanan. | Validasi ulang hash SHA-256 pada setiap `Fetch`, memicu `SHA256_MISMATCH`. |
| **Repudiation** | Pengguna menyangkal telah mengakses atau mencoba membocorkan berkas. | Audit Log JSON terstruktur dengan timestamp UTC (`ALLOW` / `DENY`). |
| **Information Disclosure** | User level `PUBLIC` mencoba membaca berkas `SECRET`, atau pod membaca Secret K8s. | Kebijakan Bell-LaPadula (*No Read Up*) & pembatasan RBAC. |
| **Denial of Service** | Node Primary gagal atau lonjakan konsumsi CPU/Memori. | Replikasi sinkron + *read fallback* otomatis ke Backup & `resources.limits`. |
| **Elevation of Privilege** | Eksploitasi celah untuk mendapat akses root atau pergerakan lateral. | Non-root UID 1000, `readOnlyRootFilesystem`, `drop: ["ALL"]`, & NetworkPolicy. |

---

## ⚙️ Panduan Instalasi & Deployment

### Tahap 1: Setup Cluster K3s Multi-Node
1. **Install K3s Server di Node 3 (Manager)**:
   ```bash
   curl -sfL https://get.k3s.io | sh -s - --node-name node-3 --write-kubeconfig-mode 644
   ```
2. **Ambil `node-token` dari Node 3**:
   ```bash
   sudo cat /var/lib/rancher/k3s/server/node-token
   ```
3. **Install K3s Agent di Node 1 dan Node 2** (ganti `<IP_NODE_3>` dan `<NODE_TOKEN>`):
   ```bash
   # Di Node 1
   curl -sfL https://get.k3s.io | K3S_URL=https://<IP_NODE_3>:6443 K3S_TOKEN=<NODE_TOKEN> sh -s - --node-name node-1

   # Di Node 2
   curl -sfL https://get.k3s.io | K3S_URL=https://<IP_NODE_3>:6443 K3S_TOKEN=<NODE_TOKEN> sh -s - --node-name node-2
   ```
4. **Verifikasi & Pelabelan Node (di Node 3)**:
   ```bash
   kubectl get nodes -o wide
   kubectl label nodes node-3 role=gateway
   kubectl label nodes node-1 role=primary
   kubectl label nodes node-2 role=backup
   ```

### Tahap 2: Build Image Docker Hardened & Distribusi ke K3s
1. **Build & Export Image**:
   ```bash
   docker build -t dcsm-gateway:v1 .
   docker build -t dcsm-storage:v1 .

   docker save dcsm-gateway:v1 -o gateway.tar
   docker save dcsm-storage:v1 -o storage.tar
   ```
2. **Import Image ke Containerd K3s masing-masing node**:
   ```bash
   # Di Node 3
   sudo k3s ctr images import gateway.tar

   # Di Node 1 dan Node 2
   sudo k3s ctr images import storage.tar
   ```

### Tahap 3: Namespace, Secret, & RBAC
```bash
kubectl create namespace dcsm

# Buat Secret mTLS dari folder certs/
kubectl create secret generic gateway-tls-secret \
  --from-file=server.key=certs/server.key \
  --from-file=server.crt=certs/server.crt \
  --from-file=ca.crt=certs/ca.crt -n dcsm

# Buat Secret JWT
kubectl create secret generic gateway-jwt-secret \
  --from-literal=JWT_SECRET="rahasia_super_aman" -n dcsm

# Terapkan ServiceAccount & RBAC
kubectl apply -f rbac.yaml
```

### Tahap 4: Deploy Microservices & NetworkPolicy
```bash
kubectl apply -f backup-storage.yaml
kubectl apply -f primary-storage.yaml
kubectl apply -f api-gateway.yaml
kubectl apply -f network-policies.yaml

# Pastikan seluruh Pod Running (1/1) dan tersebar sesuai node
kubectl get pods -n dcsm -o wide
```

---

## 🧪 Skenario Pengujian (Test Cases)

* **TC-01 — Bukti Multisite & Distribusi Node**:
  ```bash
  kubectl get nodes -o wide
  kubectl get pods -n dcsm -o wide
  ```
* **TC-02 — Upload Otentik & Replikasi Sinkron**:
  ```bash
  echo "Dokumen Uji K3s" > uji_k3s.txt
  python client.py upload uji_k3s.txt --doc_label CONFIDENTIAL --user alice --user_label CONFIDENTIAL
  ```
* **TC-03 — Kontrol Akses Bell-LaPadula (No Read Up)**:
  ```bash
  python client.py download <FILE_ID> --user bob --user_label PUBLIC
  ```
* **TC-04 — Uji Keamanan mTLS (Tanpa Sertifikat Valid)**:
  ```bash
  python client.py download <FILE_ID> --user alice --user_label PUBLIC
  ```
* **TC-05 — Uji RBAC Least Privilege**:
  ```bash
  kubectl auth can-i get secrets --as=system:serviceaccount:dcsm:sa-primary -n dcsm
  kubectl auth can-i delete pods --as=system:serviceaccount:dcsm:sa-gateway -n dcsm
  ```
* **TC-06 — Uji Isolasi NetworkPolicy Lintas-Node**:
  ```bash
  kubectl run attacker --rm -it --image=busybox -n dcsm -- nc -zv -w 3 primary-storage-svc 50052
  ```
* **TC-07 — Audit Kredensial dalam Image & Manifest**:
  ```bash
  grep -rn "rahasia_super_aman" *.yaml Dockerfile*
  docker run --rm --entrypoint ls dcsm-gateway:v1 -la /app/certs
  ```
* **TC-08 — Uji Ketahanan Failover (Primary → Backup)**:
  ```bash
  kubectl scale statefulset primary-storage --replicas=0 -n dcsm
  python client.py download <FILE_ID> --user hizkia --user_label CONFIDENTIAL
  kubectl scale statefulset primary-storage --replicas=1 -n dcsm
  ```

---

## 🚨 Incident Response Runbook (Simulasi Tampering / SHA-256 Mismatch)

### 1. Trigger Insiden
Manipulasi langsung berkas objek di disk `primary-storage-0` tanpa memperbarui `metadata.json`:
```bash
kubectl exec -it primary-storage-0 -n dcsm -- sh -c "echo 'TAMPERED_DATA' >> /app/data/objects/<FILE_ID>.bin"
```

### 2. Deteksi & Observability
Saat klien mengunduh berkas, sistem akan memblokir akses dengan pesan `CORRUPT DATA: Data on disk tampered`.
```bash
python client.py download <FILE_ID> --user alice --user_label CONFIDENTIAL

# Cek log observability
kubectl exec -n dcsm deploy/api-gateway -- tail -n 20 /app/logs/audit.json
kubectl logs -n dcsm primary-storage-0 --tail=20
kubectl get events -n dcsm --sort-by='.lastTimestamp'
```
* **Log `primary-storage-0`**: `{"node": "primary", "action": "FETCH", "file_id": "<FILE_ID>", "alert": "SHA256_MISMATCH"}`
* **Audit Log `api-gateway`**: `{"decision": "DENY", "reason": "CORRUPT DATA: Data on disk tampered"}`

### 3. Containment & Recovery
Hapus berkas korup di Primary dan pulihkan salinan bersih dari `backup-storage-0`:
```bash
# 1. Hapus objek korup di Primary
kubectl exec -n dcsm primary-storage-0 -- rm /app/data/objects/<FILE_ID>.bin

# 2. Salin objek bersih dari Backup ke Primary
kubectl cp dcsm/backup-storage-0:/app/data/objects/<FILE_ID>.bin ./clean_file.bin
kubectl cp ./clean_file.bin dcsm/primary-storage-0:/app/data/objects/<FILE_ID>.bin
rm -f ./clean_file.bin

# 3. Verifikasi pemulihan layanan
python client.py download <FILE_ID> --user alice --user_label CONFIDENTIAL
```
Hasil verifikasi akan mengembalikan berkas utuh dan mencatat status `ALLOW` (`source_primary`) pada audit log.

---

## 💡 Rekomendasi Penguatan Keamanan
1. Batasi izin `pods/exec` pada RBAC cluster hanya untuk administrator terverifikasi dan aktifkan *Kubernetes Audit Policy*.
2. Tambahkan mekanisme sinkronisasi otomatis (*self-healing*) dari Backup ke Primary saat terdeteksi anomali integritas.
3. Integrasikan log JSON ke sistem agregasi terpusat (seperti **Loki** atau **ELK Stack**) untuk peringatan (*alerting*) otomatis saat muncul `SHA256_MISMATCH`.
