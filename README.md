# Jasmine Hub

閉域網のネットワーク機器（Cisco IOS / IOS-XE / IOS-XR / NX-OS / ASA、FortiOS、PAN-OS）から、承認済みの読み取り専用コマンドだけでログ・ステータスを取得する Web アプリです。SSH（直接または踏み台1段）で取得し、1台1ファイルで無期限保存、履歴・差分比較・ZIP・メール送付・定期取得・Ping 死活監視・Termon（リアルタイムログ監視）を提供します。

仕様は [基本設計書](Jasmine_Hub_Design_v0.1.md) を正とします。実機での受入試験は未実施です。初回は隔離した検証環境で使用してください（[試験範囲と残作業](docs/acceptance.md)）。

## 導入（Ubuntu Server 24.04）

専用ホストで次を実行します。Docker と Compose v2 が未導入の場合は、インストーラーが Ubuntu のパッケージから導入します。

```sh
git clone git@github.com:lay-kuw/Jasmine.git Jasmine
cd Jasmine
sudo ./scripts/install.sh
```

最初に次の項目を質問し、その後はイメージのビルド、DB 初期化、緊急管理者の登録、systemd 登録、自動起動、疎通確認まで自動で進みます（初回ビルドは数分かかります）。

| 質問 | 入力例 | 説明 |
|---|---|---|
| FQDN または IPv4 | `jasmine.example.local` | ブラウザでアクセスする名前。証明書の SAN と一致させる |
| 緊急管理者の接続元 IP | `10.0.0.10,10.0.0.0/28` | ローカル管理者 `admin` でログインできる端末の IP または CIDR |
| 許可 CIDR | `10.10.0.0/16,192.168.1.0/24` | SSH・Ping で接続してよい機器と踏み台の範囲。空欄はすべて拒否 |
| LDAP / SMTP ホスト名 | `dc01.example.local,smtp.example.local` | 接続を許可するディレクトリ・メールサーバー。空欄はすべて拒否 |
| Web の HTTPS ポート | 空欄（443） | ブラウザでアクセスするポート。空欄なら 443 |
| admin パスワード | 16文字以上 | 固定の初期パスワードはありません |

完了後 `https://<FQDN>/`（443 以外にした場合は `https://<FQDN>:<ポート>/`）を開き、「緊急管理者ログイン」から `admin` でサインインします。状態確認は次のとおりです。

```sh
sudo /opt/jasmine/scripts/verify.sh
sudo systemctl status jasmine
```

- 外部に公開するポートは HTTPS の 1 つだけです（既定 443）。導入後に変えるときは `sudo /opt/jasmine/scripts/port.sh 8443` のように実行します。設定ファイルの更新、再起動、疎通確認まで行います。ファイアウォールの許可も合わせて変更してください。
- 証明書を用意しない場合は 30 日有効の自己署名証明書を生成します。運用前に内部 CA の証明書（`/etc/jasmine/tls/fullchain.pem`, `server.key`）へ交換してください。
- 設定は `/etc/jasmine`、データは `/var/lib/jasmine`、運用スクリプトは `/opt/jasmine` に置かれます。`/etc/jasmine/key` は資格情報の暗号鍵です。紛失すると保存済みの資格情報を復号できません。
- 無人導入では `INSTALL_HOST` `INSTALL_ADMIN_IPS` `INSTALL_CIDRS` `INSTALL_SERVERS` `INSTALL_PORT` `INSTALL_ADMIN_PASSWORD` を環境変数で渡せます（`sudo -E` が必要）。
- 証明書交換、閉域網へのオフライン配布、バックアップ・更新・復元は [導入・運用マニュアル](docs/install.md) を参照してください。

### 更新

```sh
cd Jasmine
git pull
sudo ./scripts/upgrade.sh /mnt/backup/$(date +%Y%m%d)-data /mnt/keys/$(date +%Y%m%d)-keys
```

更新前に DB・ログ・鍵をバックアップし、別 DB でマイグレーションを試行してから本番 DB を移行します。

## 最初の操作

1. **管理 → 機器グループ / LDAP** で機器グループを作成し、LDAP / AD のグループとロール（Admin / Operator / Viewer / Auditor）・機器グループの割り当てを登録します。一般利用者は LDAP でサインインします。
2. **管理 → 認証情報 / 踏み台** で機器と踏み台の資格情報を別々に登録します。ホスト鍵は信頼できる経路で確認した `SHA256:...` 形式の指紋を登録します。未登録・不一致は接続を拒否します。SHA-1 鍵交換や ssh-rsa しか使えない旧機器は、機器ごとに期限付きの「旧式 SSH 例外」を設定します（[詳細](docs/install.md#旧式-ssh-の例外)）。
3. **デバイス** で機器を登録します（CSV 一括登録はプレビュー後に確定）。Ping を有効にすると 60 秒周期の死活監視が始まります。定期的な SSH 接続確認は行いません。
4. **ログ取得** で機器、プロファイル、コマンドを選んで実行します。コマンドは技術の分類ごとにまとまっています（基本情報、ハードウェア、インターフェース、L2・近隣、ルーティング・VRF、BGP、OSPF、EIGRP、IS-IS・RIP、BFD、冗長化（HSRP・VRRP・GLBP・HA・vPC）、マルチキャスト、MPLS・EVPN・VXLAN、VPN、ACL・ポリシー・NAT、NTP・DHCP、ログ）。全コマンドは [登録コマンド一覧](docs/commands.md) を参照してください。
   - 機器に VRF / VDOM / vsys / ASA コンテキストを登録しておくと、取得時に選んだコンテキストごとに対応コマンド（画面に印が付きます）を実行します。Cisco は VRF 指定の構文、FortiOS は `sudo <VDOM>`、ASA は `changeto context`、PAN-OS は `target-vsys` で切り替えます。設定モードには入りません。
   - FortiOS（VDOM 有効）と ASA（マルチコンテキスト）でコンテキストを選ばなかった場合は、登録済みのすべてのコンテキストで実行します。
   - 機能が未設定でエラーになったコマンドは記録し、残りのコマンドを続けて実行します（ジョブは「一部成功」になります）。
5. **取得履歴** でログを表示し、ZIP、差分比較、メールを使います。ログは手動削除まで残ります。機密指定のログはマスク表示され、ZIP・メールの対象外です。
6. **スケジュール** で秒間隔または JST の 5 フィールド Cron を指定して定期取得します。通知メールは事前に SMTP 設定と許可宛先を登録します。
7. **Termon** は IOS / IOS-XE の読み取り専用リアルタイム監視です（他 OS は機器設定でポーリング方式を明示的に有効化した場合のみ）。開始時に保存の有無を選びます。

## 構成

| ディレクトリ | 内容 |
|---|---|
| `backend/` | FastAPI、SQLAlchemy、Celery。`drivers/` が SSH ドライバー（Paramiko） |
| `frontend/` | React、TypeScript、Vite、TanStack、Monaco。外部 CDN 不要 |
| `migrations/` | Alembic |
| `deploy/` | Docker Compose、Dockerfile、nginx、systemd |
| `scripts/` | install / upgrade / backup / restore / verify / port / export |
| `tests/` | 単体・統合試験（外部機器・ディレクトリ・メールサーバーは使用しない）。`simulator.py` は 7 OS の模擬 CLI |
| `prototype/` | 操作感確認用の旧デモ。本番とは無関係 |

コンテナは nginx、api（Termon を含む）、worker-capture、worker-mail、worker-ping、scheduler、postgres、redis です。DB がジョブの正本で、Redis は配送のみに使います。

## 開発・試験

Python 3.12 と Node.js 22 を使います。

```sh
python3.12 -m venv .env312
. .env312/bin/activate
pip install -r requirements-dev.txt
python -m pytest tests -q          # 7 OS の模擬 CLI に実 SSH で全コマンドを流す試験を含む
./scripts/integration.sh          # 一時 PostgreSQL / Redis を使う統合試験

cd frontend
npm ci
npm run build
npm test
```

ブラウザ試験（`python frontend/tests/browser.py`）には Playwright の Chromium が必要です。既存の Chromium は環境変数 `CHROME` で指定できます。詳細は [試験範囲と設計差分](docs/acceptance.md) を参照してください。
