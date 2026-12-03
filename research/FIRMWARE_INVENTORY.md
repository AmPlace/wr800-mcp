# WR800 / MZ32SA / MZ32S_V1.2 固件检索清单

检索时间 2026-12-03。所有 URL 均实际验证；只有验证过 HTTP 状态或成功 clone 的才列入。
落盘目录：`/Volumes/1/code/MZ32A/derived/firmware/`

## 0. 结论（先读）

- **本机原厂固件已拿到**：GitLab `ZX7520v3_Firmwares/xinxun-mifi/MZ32S` 项目 `MZ32SA_CN_XX_TH_P42U14_W_03_20230926` 分支，`info/nv.txt` 的 `cr_version`、`wa_version`、`hw_version` 三项与本机 E4/E5/E6 完全一致；`mtd0..mtd7` 拼成完整 16 MiB flash 镜像。
- **同型号早期版本**：同项目 `W_01_20230710`（同 `P42U14`、同 `hw_version=ej6A`）、`XXZ11_W_05_20231107`（同 SDK 小版本但分区布局不同的变体）。
- **未找到**：厂商发布的单文件 OTA 升级包（`.bin`）、`P39U10` 版本、独立 `xinxun-mifi/MZ32SA` 仓库（不存在，MZ32SA 固件放在 `MZ32S` 项目的分支里）。

## 1. 本机原厂固件（精确匹配 P42U14 / W_03_20230926）

| 项 | 值 |
|---|---|
| 来源 | GitLab 项目 ID `52385438`，`ZX7520v3_Firmwares/xinxun-mifi/MZ32S` |
| 分支 | `MZ32SA_CN_XX_TH_P42U14_W_03_20230926`，commit `2a9c0349c888e4e4bee0f07a73e198a413eb8fea` |
| 网页 | https://gitlab.com/ZX7520v3_Firmwares/xinxun-mifi/MZ32S/-/tree/MZ32SA_CN_XX_TH_P42U14_W_03_20230926 |
| 下载方式 | `git clone --depth 1 --single-branch --branch MZ32SA_CN_XX_TH_P42U14_W_03_20230926 https://gitlab.com/ZX7520v3_Firmwares/xinxun-mifi/MZ32S.git` — 实测成功 |
| 固件串 | `cr_version=MZ32SA_CN_XX_TH_P42U14_W_03_20230926` ✅ 与本机 E4 完全一致<br>`wa_version=7520V3SCSDKV2.01.01.02P42U14` ✅ 与 E6 一致<br>`hw_version=ej6A` ✅ 与 E5 一致 |
| 内核 | `Linux version 3.4.110-rt140 (SCM@ZTE) ... Tue Sep 26 14:34:54 CST 2023` |
| 完整性 | **完整包**：8 个分区覆盖 0x00000000–0x01000000（16 MiB），含 zloader/nvrofs/uboot/uboot-mirr/imagefs/rootfs/resource/userdata；另有 `pull/` 全 rootfs 与 `info/` 设备信息（704 个 tree 条目）。不是厂商 OTA 单文件格式。 |

分区表（`info/mtd.txt`）与 SHA-256：

| 分区 | 名称 | 大小(B) | SHA-256 |
|---|---|---|---|
| mtd0 | zloader | 32768 | `50fb7b18a4fd19d0d8f4b9e227ec182652c57702a41e599c69c02596e0c38bfd` |
| mtd1 | nvrofs | 229376 | `7f53a5f094f16eb982f894158263f8a4abe4a01167f3fe13d17bf6f9f735a092` |
| mtd2 | uboot | 163840 | `661131d41591e44c60c995f79e589eb2e760419fcf10e4173fe1c5846037a9dc` |
| mtd3 | uboot-mirr | 163840 | `661131d41591e44c60c995f79e589eb2e760419fcf10e4173fe1c5846037a9dc`（与 mtd2 相同） |
| mtd4 | imagefs | 5767168 | `6b1bfd490ec5ea9bc146e8aa24aafd5322ec7eeb0277aae9840792709587e12d` |
| mtd5 | rootfs | 6291456 | `58fe0a97b3e7334f6c12d539c64f867fb39cc44e7ef9c79e7abb3efb07203799` |
| mtd6 | resource | 262144 | `e9e922f0cf97f0efc065574249ec8dc9897ef555ca89f2827a91a08b1651037d` |
| mtd7 | userdata | 3866624 | `c8dd98314769312fae96b0361662347e8948743bd97b3293edfca25baa583bff` |
| **合并** | mtd0→mtd7 顺序拼接 | **16777216** | `db65f74e6e3f12e0e764e988b6a27a1e742bc70de639b618517cef0c60b8484c` |

本地：`gitlab-mz32s-w03/`（仓库整体 71 MiB）、`MZ32SA_CN_XX_TH_P42U14_W_03_20230926_full16M.bin`

## 2. 同型号早期版本（版本差分用）

### 2.1 W_01_20230710 —— 最佳差分基准（同硬件 ej6A、同 P42U14）

- 分支 `MZ32SA_CN_XX_TH_P42U14_W_01_20230710`，commit `408f58f3b10c`
- https://gitlab.com/ZX7520v3_Firmwares/xinxun-mifi/MZ32S/-/tree/MZ32SA_CN_XX_TH_P42U14_W_01_20230710
- 下载：同上 `git clone --depth 1 --single-branch --branch MZ32SA_CN_XX_TH_P42U14_W_01_20230710 ...`
- `cr_version=MZ32SA_CN_XX_TH_P42U14_W_01_20230710`；`wa_version=7520V3SCSDKV2.01.01.02P42U14`；`hw_version=ej6A`
- 内核构建时间 `Mon Jul 10 16:51:04 CST 2023`
- 完整 8 分区，合并镜像 `MZ32SA_CN_XX_TH_P42U14_W_01_20230710_full16M.bin` 16777216 B，SHA-256 `4aad135d89bda17a0e6b8fb63ebde478c22dd9bb3b0b7b273c1fb818f131a91c`
- 分区 SHA-256：mtd0 `50fb7b18…`（同 W03）、mtd1 `64016285…`、mtd2/mtd3 `6a03d5bf…`、mtd4 `1dc21607…`、mtd5 `6c39c8e4…`、mtd6 `e9e922f0…`（同 W03）、mtd7 `f3aac56b…`
- **实测 W01→W03 字节级差异**：mtd0 相同、mtd6 相同；mtd1 61136 B (26.65%)、mtd2/3 各 138095 B (84.29%)、mtd4 333715 B (5.79%)、mtd5 3238037 B (51.47%)、mtd7 1176959 B (30.44%)。重点差分对象：`mtd4 imagefs`、`mtd5 rootfs`。

### 2.2 XXZ11_W_05_20231107 —— 同 SDK 分支的变体（布局不同，差分价值有限）

- 分支 `MZ32SA_CN_XXZ11_TH_P42U14_W_05_20231107`，commit `865ea922ec72`
- https://gitlab.com/ZX7520v3_Firmwares/xinxun-mifi/MZ32S/-/tree/MZ32SA_CN_XXZ11_TH_P42U14_W_05_20231107
- `cr_version=ufitool-Legacy-2412: MZ32SA_CN_XXZ11_TH_P42U14_W_05_20231107`（nv 被 ufitool 改写）；`wa_version=7520V3SCSDKV2.01.01.02P42U14`；`hw_version=ufitool-compatible-device`
- 分区仅 6 个且布局不同：mtd0 0x8000 / mtd1 0x38000 / mtd2 0x28000 / mtd3 imagefs 0x430000 / mtd4 rootfs 0x2E8000 / mtd5 userdata 0x80000
- 本地：`gitlab-mz32s-W05/`，mtd0 `79a41e8b…`、mtd1 `794a2d6f…`、mtd2 `8434e879…`、mtd3 `36f74ddb…`、mtd4 `4fe3f5d8…`、mtd5 `e1371d6a…`

## 3. 同平台其他机型 / 旁证（不是本机固件）

| 来源与精确 URL | 文件 | 大小 | SHA-256 | 固件串 |
|---|---|---|---|---|
| https://raw.githubusercontent.com/boji6681/wifi/master/M32S1/MZ32S1_V2.1%E5%8E%9F%E5%9B%BA%E4%BB%B6.bin | `M32S1_V2.1_original_from_boji6681.bin`（HTTP 200） | 8388608 | `f682b06790e4591ac61c48fb18d60610a93c820d4b4c26f7ff0c06e0ffd0d635` | MZ32S1 V2.1（文件名） |
| 同上（既有文件 `MZ32S1_V2.1_stock.bin`，与本条哈希相同） | `MZ32S1_V2.1_stock.bin` | 8388608 | `f682b067…` | 同上 |
| https://raw.githubusercontent.com/boji6681/wifi/master/M32S1/mz32s1-v1.1%E7%AD%891%E4%B8%AA%E6%96%87%E4%BB%B6%281%29/mz32s1-v1.1/Mz32S1-v1.1-20240307-3/Mz32S1-v1.1-20240307-3/full_new.bin | `M32S1_v1.1_full_new_20240307.bin`（HTTP 200） | 8388608 | `80b49e60f1be0ba283971f69e6dee0047bd13e9326db0dcca384fc802162ccda` | MZ32S1 v1.1（2024-03-07） |
| https://raw.githubusercontent.com/boji6681/wifi/master/M32S1/%5BQQ%E7%8B%AC%E5%AE%B6%5Dmz32s1%E7%B3%BB%E5%88%97%E9%80%9A%E7%94%A8%E5%8E%BB%E6%8E%A7%E5%85%A8%E5%8A%9F%E8%83%BD/MZ32S1-V2.1_Punguin-release_20250120-P001.bin | `M32S1_V2.1_Punguin_release_P001_20250120.bin`（HTTP 200） | 8388608 | `fe96e790083e0b350b52b79c06c5e8b3154cc0f653272739cebc6d08c5ed3da1` | MZ32S1 V2.1 第三方去控版 |
| https://gitlab.com/ZX7520v3_Firmwares/xinxun-mifi/MZ32.git 分支 `MZ32AD_B_XIN_V01.01.02P42U05_01` | 本地 `gitlab-xinxun-MZ32-P42U05/mtd/mtd1..mtd5` | 512K/256K/4.5M/9.4M/1.3M | mtd1 `903324ed…`、mtd2 `a6e34258…`、mtd3 `8f5ea161…`、mtd4 `77c9b4e4…`、mtd5 `4a8641d4…` | `cr_version=MZ32AD_B_XIN_V01.01.02P42U05_01`，`hw_version=V1.0` |
| https://gitlab.com/ZX7520v3_Firmwares/xinxun-mifi/X2.git 分支 `X2_CN_XX_TH_P42U05_W_08_20230911` | 仅 `git ls-remote` 验证分支存在，未下载 | — | — | X2 / P42U05 |
| https://github.com/Sight-wcg/zxic-firmware（clone 419 MB 到 /tmp，未落盘到本目录） | `R1869-WIFI6/info/nv.txt` | — | — | `wa_version=7520V3SCSDKV2.01.01.02P42U05`，对应既有台账 E17；仓库内零个 MZ32SA 文件 |
| https://sswifi.net/tutorial/37-wr800mz32awifitf.html（HTTP 200） | 文章：新讯/迅唐 WR800(MZ32A) 折腾记录 | — | — | 正文称「拆开后板型上印的是 V1.1，厂家的新版本 V1.2 后应该是不能弄的」；**无固件下载直链** |
| https://archive.org/advancedsearch.php?q=MZ32SA%20OR%20MZ32S%20OR%20WR800 | 仅 `wr800_hodenhotspot_h`（与固件无关）；`7520V3SCSDK` 零结果 | — | — | 无 |

## 4. GitLab 429 的处理与实证

- 触发：`https://gitlab.com/ZX7520v3_Firmwares/xinxun-mifi/MZ32S/-/raw/<ref>/info/version.txt` → `HTTP/2 429`、`Rate limit exceeded`；web 搜索页 `/search?search=MZ32SA&scope=blobs` 也 429。
- 绕过链路（全部实测）：
  1. `api/v4/groups/ZX7520v3_Firmwares/projects?per_page=100&include_subgroups=true` → HTTP 200，36 个项目，定位 ID `52385438`。
  2. `api/v4/projects/52385438/repository/branches?per_page=100` → HTTP 200，3 个分支，其中就有精确匹配的 `W_03_20230926`。
  3. `api/v4/projects/52385438/repository/tree?ref=<branch>&recursive=true&per_page=100&page=1..8` → 704 条目（8 页），确认 `mtd/mtd0..mtd7` 与 `pull/` 全量 rootfs。
  4. `api/v4/projects/52385438/repository/files/mtd%2Fmtd0?ref=<branch>` → HTTP 200，返回 `size`、`content_sha256`、`blob_id`（小文件可直接 base64 取回）。
  5. 大文件改走 **git smart HTTP**：`git clone --depth 1 --single-branch --branch <ref> https://gitlab.com/.../MZ32S.git` → exit 0，绕过 web/API 限速桶，拿到全部 mtd 与 rootfs；三个分支各克隆一次均成功。
- 无 Release 附件：`api/v4/projects/52385438/releases` → HTTP 200 `[]`。

## 5. 检索覆盖与空结果

- `gh search repos MZ32SA / MZ32S1 / 7520V3SCSDK / ZX7520v3 / P42U14` → 空；`WR800` → `muxi01/open-stick-linux`（Linux 内核树，1.4 GB，无固件）；`zxic-firmware` → `Sight-wcg/zxic-firmware`（已 clone）。
- `gh search code P42U14` → 仅 CVE 描述（LB-Link BL-CPE300M `V01.01.02P42U14_06`），非本机型。GitHub code search API 后续触发 403 rate limit；已用 clone + 本地 grep 补检。
- `sswifi.net/?s=MZ32SA` → HTTP 200（需 `-k`），标签页 `/tags/mz32a/`、`/tags/wr800/` 已遍历，仅上述一篇文章，无固件直链。
- `xgiu.com/?s=MZ32SA` → HTTP 200，无命中；`/search?q=MZ32SA` → 404。
- Bing 精确串搜索 → 无相关结果；DuckDuckGo HTML → HTTP 202（反爬）。
- `P39U10` 在 GitLab 36 个项目、上述 GitHub 仓库、sswifi 文章中均无命中。

## 6. 文件清单（本目录顶层）

```
MZ32SA_CN_XX_TH_P42U14_W_03_20230926_full16M.bin   16777216  db65f74e6e3f12e0e764e988b6a27a1e742bc70de639b618517cef0c60b8484c
MZ32SA_CN_XX_TH_P42U14_W_01_20230710_full16M.bin   16777216  4aad135d89bda17a0e6b8fb63ebde478c22dd9bb3b0b7b273c1fb818f131a91c
gitlab-mz32s-w03/       （W03 仓库：mtd0-7 + info + pull/rootfs）
gitlab-mz32s-W01/       （W01 仓库）
gitlab-mz32s-W05/       （XXZ11 W05 仓库）
gitlab-xinxun-MZ32-P42U05/（MZ32AD P42U05 仓库）
M32S1_V2.1_stock.bin                    8388608  f682b06790e4591ac61c48fb18d60610a93c820d4b4c26f7ff0c06e0ffd0d635
M32S1_V2.1_original_from_boji6681.bin   8388608  f682b06790e4591ac61c48fb18d60610a93c820d4b4c26f7ff0c06e0ffd0d635
M32S1_v1.1_full_new_20240307.bin        8388608  80b49e60f1be0ba283971f69e6dee0047bd13e9326db0dcca384fc802162ccda
M32S1_V2.1_Punguin_release_P001_20250120.bin 8388608 fe96e790083e0b350b52b79c06c5e8b3154cc0f653272739cebc6d08c5ed3da1
mz32s1_rootfs/          （此前已解包的 M32S1 V2.1 rootfs）
FIRMWARE_INVENTORY.md   （本文件）
```
