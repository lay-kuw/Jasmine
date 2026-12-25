# Jasmine Hub 導入・運用

## 初回導入

Ubuntu Server 24.04 LTS 専用ホストを想定。8 vCPU、16 GB RAM、OS 100 GB、ログ 1 TB が設計上の初期案。空き TCP ポート 1 つ（既定 443）、Python 3、OpenSSL、curl、systemd、Docker Engine と Compose v2 を使用。Docker が未導入の場合、オンライン導入では Ubuntu の Docker パッケージを apt で導入する。専用ホストの UID/GID 16001 を他の用途に割り当てない。

1. 承認済みのソースを `git clone` などで取得し、リポジトリのルートで `sudo ./scripts/install.sh` を実行する。質問は最初にまとめて行い、その後はビルドから起動確認まで自動で進む。サービスは OS 起動時に自動起動する。無人導入では `INSTALL_HOST` `INSTALL_ADMIN_IPS` `INSTALL_CIDRS` `INSTALL_SERVERS` `INSTALL_PORT` `INSTALL_ADMIN_PASSWORD` を環境変数で指定し `sudo -E` で実行する。
2. 利用する FQDN または IPv4、緊急管理者の送信元 IP、管理する機器・踏み台の CIDR、LDAP/SMTP 接続先ホスト名、Web の HTTPS ポート（空欄は 443）を入力。複数は空白なしのカンマ区切り。許可するネットワークは必要最小限にする。緊急管理者の接続元は nginx から見える IP を使用する。
3. 緊急管理者 `admin` のパスワードを16文字以上で設定。固定パスワードはない。`https://指定したホスト名/`（443 以外は `https://指定したホスト名:ポート/`）を開く。
4. `sudo /opt/jasmine/scripts/verify.sh` で HTTPS、DB、Redis、各サービスを確認。`sudo systemctl status jasmine`、`sudo journalctl -u jasmine` で起動状態を確認。個別ログは `sudo docker compose -f /opt/jasmine/deploy/compose.yaml --env-file /etc/jasmine/settings logs --tail 100` を使用する。`docker compose config` の通常出力は秘密情報を含むため共有しない。

## 証明書・接続制限

初回導入前に `/etc/jasmine/tls/fullchain.pem`（サーバー証明書から中間 CA の順）と `/etc/jasmine/tls/server.key`（パスフレーズなし PEM）を用意する。未指定時は試験用の自己署名証明書を生成する。有効期間は30日。運用前に内部 CA 署名済みの証明書へ交換し、クライアントに CA を配布する。証明書の SAN とアクセス URL は一致させる。LDAP / SMTP の内部 CA は `/etc/jasmine/trust/ca.pem` に PEM で配置。交換時は TLS ファイルを所有者 16001:16001、0400、CA 証明書を 0644 にして `sudo systemctl restart jasmine`。

公開ポートは nginx の HTTPS 1 つのみ（既定 443、`/etc/jasmine/settings` の `JASMINE_PORT`）。導入後の変更は `sudo /opt/jasmine/scripts/port.sh <ポート>` を使う。設定の書き換え、使用中ポートの確認、再起動、疎通確認を行い、Origin 検証も新しいポートに合わせる。ファイアウォールやロードバランサーの許可は管理者が合わせて変更する。API は nginx と共有する Unix ソケットで待ち受ける。管理端末からのアクセス、機器 CIDR、踏み台、内部 DNS・NTP・LDAP・SMTP 宛のみを許可するようネットワーク側でも制限する。Docker 公開ポートへの制限は適用後に必ず別端末から確認する。Compose のネットワーク分離だけでは外向き通信を制限できない。`/etc/jasmine/settings` は root 限定。`DB_PASS`、`REDIS_PASS`、`PG_ADMIN_PASS` は既存 DB との整合性を保つ。`/etc/jasmine/key` は設定情報の暗号鍵。再生成すると保存済み資格情報を復号できなくなる。

## 閉域配布

配布ビルドと導入先の OS・CPU アーキテクチャを合わせる。オンライン側で `sudo ./scripts/export.sh /srv/jasmine-release /srv/approved-debs` を実行する。第2引数は任意。閉域側に Docker がない場合、対象 OS と同じクリーンな検証 VM で、事前に `sudo apt-get --download-only install docker.io docker-compose-v2 openssl ca-certificates curl` を実行し、必要な依存を含む検証済み deb 一式だけを第2引数のディレクトリへ用意する。依存不足は閉域持込前にネットワークを遮断した VM で確認する。

配布物にはイメージ、イメージ ID、UI の CycloneDX、Python・OS パッケージ一覧、導入スクリプト、ハッシュを含む。ビルド時のベースイメージタグは更新され得るので、各リリースの `images.lock` と tar を保存する。サードパーティーの再配布条件を確認し、licenses/ に自動収集した著作権表示を確認し、不足するライセンスや対応ソースも別途添付する。Alpine 系ではイメージ内にライセンス本文のないパッケージもある。署名は配布元の管理鍵で行い、受領側では別経路で確認した公開鍵を使用する。署名確認前に配布物を実行しない。

```sh
# 配布元の承認済み署名鍵で署名する。署名鍵は配布しない
cd /srv/jasmine-release
sudo openssl dgst -sha256 -sign /secure/signing.pem -out SHA256SUMS.sig SHA256SUMS

# 導入先は別経路で検証した公開鍵を先に用意する
sudo install -o root -g root -m 0644 /trusted/release.pub /etc/jasmine-release.pub
# 配布物を専用の読み取り専用媒体に配置し、ルートで照合してから実行する
openssl dgst -sha256 -verify /etc/jasmine-release.pub -signature SHA256SUMS.sig SHA256SUMS
sha256sum --strict -c SHA256SUMS
./scripts/check-release.sh "$PWD"
sudo ./scripts/install.sh --offline "$PWD"
```

署名検証には OpenSSL と Python 3 が必要。配布物内のプログラムを実行する前に、上記の署名確認とハッシュ照合が両方成功したことを確認する。未登録ファイルとシンボリックリンクは拒否される。インストーラーも署名を再確認する。オフライン導入はイメージを読み込み、イメージ ID を検証して起動する。ビルドと pull は行わない。秘密情報とバックアップは配布物に同梱しない。

## バックアップ・更新・復元

稼働中の保存処理を終え、保守時間を確保する。DB・データ用と鍵用に別の暗号化された保管場所を用意する。パスは毎回未使用のものを指定。バックアップは root 所有であり、スクリプト自身はアーカイブを暗号化しない。

```sh
sudo /opt/jasmine/scripts/backup.sh /mnt/data/backup01 /mnt/keys/backup01
# 新リリースで更新する場合。バックアップを取得してから入れ替える
sudo ./scripts/upgrade.sh /mnt/data/backup02 /mnt/keys/backup02 --offline "$PWD"
# 障害復旧時。バックアップと同版の配布フォルダを使用
sudo ./scripts/restore.sh /mnt/data/backup01 /mnt/keys/backup01 "$PWD"
```

バックアップはサービスを停止して PostgreSQL とログを保存し、別の保管先に設定・暗号鍵・TLS 鍵を保存して再開する。更新時は停止状態を保持し、更新前イメージのタグと設定を /var/lib/jasmine/upgrade.* に記録する。PostgreSQL 領域には一時複製 DB 1個分の空きも必要。バックアップを別 DB に復元し、マイグレーションと緊急管理者の存在確認に合格してから実 DB を移行する。実 DB 移行前のエラーでは旧イメージと設定を使った再開を試みる。再開に失敗した場合、またはデータ退避先に migration-started が作成された後のエラーでは、稼働状況を確認し外部アクセスを止め、旧版の配布物とバックアップから別ホストへ復元する。旧版で移行済み DB を起動しない。更新完了後に旧イメージを削除する場合は管理者が保持要件を確認する。復元先は `/etc/jasmine`、`/opt/jasmine`、`/var/lib/jasmine` が存在しない新規ホストに限定。信頼済みのアーカイブのみ使用する。復元はログインセッションを破棄し、Redis キューは再利用しない。未完了のジョブと送信状態を確認し、送信先の受理状況が不明なメールは重複送信を防ぐため手動確認する。資格情報復号、取得履歴、ログの整合性、バックアップ復元時間、外部通信遮断をリリースごとに検証する。RPO 24時間と RTO 4時間は目標値で未測定。

## 機器の承認

SSH ホスト鍵は別経路で確認した `SHA256:...` 指紋を機器と踏み台に個別登録する。未登録、不一致、未対応方式は拒否。踏み台 Ping は Linux の固定 `/usr/bin/ping` の実行が許可される場合のみ有効にする。資格情報には読み取り専用の機器側 AAA を適用する。

| OS | コンテキスト | 切替方法 | Termon 候補 | 実機検証 |
|---|---|---|---|---|
| IOS / IOS-XE | VRF | VRF 指定の構文（`show ip route vrf X` など） | STREAM | 未実施 |
| IOS-XR / NX-OS | VRF | VRF 指定の構文（`show bgp vrf X summary` など） | 未対応 | 未実施 |
| ASA | セキュリティコンテキスト | `changeto context X` → 実行 → `changeto system`。または Context 専用アカウント | 未対応 | 未実施 |
| FortiOS | VDOM | `sudo X <コマンド>`、全体は `sudo global`（7.0 以降）。または VDOM 専用アカウント | 未対応 | 未実施 |
| PAN-OS | vsys | `set system setting target-vsys X` → 実行 → `none` に戻す。または vsys 専用アカウント | 未対応 | 未実施 |

コマンドと各 OS の実行文字列は [登録コマンド一覧](commands.md) を参照。

### 旧式 SSH の例外

既定では SHA-1 鍵交換、ssh-rsa（SHA-1 署名）、CBC 暗号、SHA-1 / MD5 の MAC を使用しない。これらしか提供しない旧機器は、管理者が機器の編集画面で「旧式 SSH 例外」を設定した場合だけ接続できる。必要なアルゴリズムを互換性試験で確認して最小限だけ選び、理由・承認者・期限（最長1年、JST の当日末まで）を入力する。例外は対象機器への接続にだけ適用し、踏み台と他の機器には適用しない。期限を過ぎると `LEGACY_SSH_EXPIRED` として接続を拒否し、一覧に「旧式SSH 期限切れ」と表示する。ssh-dss（DSA 鍵）は SSH ライブラリが対応していないため接続できない。

| 種類 | 選択できる方式 |
|---|---|
| 鍵交換 | diffie-hellman-group14-sha1、diffie-hellman-group-exchange-sha1、diffie-hellman-group1-sha1 |
| ホスト鍵・公開鍵署名 | ssh-rsa |
| 暗号 | aes128-cbc、aes192-cbc、aes256-cbc、3des-cbc |
| MAC | hmac-sha1、hmac-sha1-96、hmac-md5、hmac-md5-96 |

コンテキストは機器の編集画面で名前を登録する（VRF 名、VDOM 名、コンテキスト名、vsys 名）。既定では機器の資格情報のまま上表の方法で切り替えるため、そのアカウントに切替コマンドの実行権限が必要。権限を分けたい場合や `sudo` のない旧 FortiOS では、コンテキストごとに対象だけを閲覧できるアカウントを割り当てる（同じ機器・同じホスト鍵に限る）。全コマンドを既定のコンテキストで 1 回実行し、コンテキスト対応のコマンドは選択したコンテキストごとにも実行する。FortiOS（VDOM 有効）と ASA（マルチコンテキスト）では既定のコンテキストでは実行できないため、選択した（未選択なら登録済みの全）コンテキストで実行する。機能未設定などの CLI エラーは記録して次のコマンドへ進む。実機の OS 版、権限、ページング、コマンド実行結果を承認環境で照合し、運用前に検証記録を残す。設定モードへの遷移や自由入力 CLI は提供しない。

## Installation and recovery

Use a dedicated Ubuntu Server 24.04 host with one free TCP port for HTTPS (443 by default; change it later with `scripts/port.sh PORT`). Reserve UID/GID 16001. Provision an internal CA certificate chain and key in `/etc/jasmine/tls` as `fullchain.pem` and `server.key`. Without these files, installation creates a 30-day test certificate. Use the internal CA bundle at `/etc/jasmine/trust/ca.pem` for LDAP and SMTP.

Run `sudo ./scripts/install.sh` in a verified checkout (for example a `git clone`). All questions are asked up front; set `INSTALL_HOST`, `INSTALL_ADMIN_IPS`, `INSTALL_CIDRS`, `INSTALL_SERVERS`, `INSTALL_PORT` and `INSTALL_ADMIN_PASSWORD` with `sudo -E` for unattended installation. Enter the FQDN or IPv4 address, emergency access source IPs, approved target and jump CIDRs, LDAP/SMTP host names and a unique admin password of at least 16 characters. Separate lists with commas. Restrict network access outside Docker as well. Check `sudo /opt/jasmine/scripts/verify.sh`. The systemd unit is `jasmine.service`.

For isolated deployments, build a matching release using `scripts/export.sh`. Supply the approved Ubuntu package set if Docker and Compose v2 are absent. Sign SHA256SUMS with OpenSSL dgst -sha256, save SHA256SUMS.sig, and provision the verified public key separately as /etc/jasmine-release.pub. Run the OpenSSL signature verification and SHA256 checks shown above before executing any scripts on the media. Review collected notices in licenses/ and verify redistribution obligations. Use `sudo ./scripts/install.sh --offline "$PWD"`. Preserve each image archive and its ID list. Keep backups and secrets out of release media.

During a maintenance window, run `backup.sh DATA_PATH KEY_PATH` with separate, new locations on encrypted storage. The service stops temporarily. Use `upgrade.sh DATA_PATH KEY_PATH --offline RELEASE_PATH` to back up and upgrade. Reserve space for a trial database restore and migration. If the upgrade fails before the migration-started marker is written, the installer attempts to restart the previous release. After that marker, never start old code on the migrated database. Legacy SSH algorithms (SHA-1 key exchange, ssh-rsa, CBC ciphers, SHA-1/MD5 MACs) are disabled by default. An administrator may approve a per-device exception with a reason, approver and expiry of at most one year; it never applies to jump hosts or other devices, and expired exceptions refuse connections. DSA (ssh-dss) is not supported. Restore only trusted backups on a clean host with `restore.sh DATA_PATH KEY_PATH RELEASE_PATH` using the original release. Check authentication, encrypted credentials, artifacts and pending work before resuming operations.
