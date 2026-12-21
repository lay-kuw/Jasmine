# Jasmine Hub 基本設計書 Ver.0.1

- - 規範：MUST は必須、SHOULD は推奨。初期値は管理者が安全な範囲で変更可能。

## 1. 要件・対象範囲

| 項目 | 仕様 |
|---|---|
| 管理規模 | 50～300台、同時利用10～20人（設計目標） |
| 実行環境 | Ubuntu Server 24.04 LTS、完全閉域網 |
| 対象OS | Cisco IOS / IOS-XE / IOS-XR / NX-OS / ASA、FortiOS、PAN-OS |
| 機器情報取得 | SSHのみ、直接または踏み台1段 |
| 踏み台認証 | パスワード・SSH秘密鍵（パスフレーズ対応） |
| Web認証 | LDAP / Active Directory、緊急用ローカル管理者（提案） |
| コマンド | 登録・承認済みプロファイルおよび登録済みコマンド個別選択 |
| 死活監視 | Ping（ICMP）、定期SSH/TCPチェックなし |
| リアルタイム監視 | Termon、開始時に保存有無を選択 |
| 保存 | 取得単位・デバイス単位で1ファイル、無期限・手動削除 |
| メール | 内部SMTP、複数ログZIP、サイズ超過時に送信方式を選択 |
| UI | 日本語/英語、ライト/ダーク切替 |
| 対象外 | Syslog受信、SNMP、機器API、設定変更、自由入力CLI、メンテナンス案件管理、Telnet |

旧式SSH対応はSSHを実装している旧機器に限る。SSH非対応機器は対象外。

## 2. アーキテクチャ

```mermaid
flowchart TD
  B[Browser] -->|HTTPS/WSS| N[Nginx + React static files]
  N --> A[FastAPI]
  A --> P[(PostgreSQL)]
  A --> R[(Redis)]
  A --> L[LDAP / AD]
  S[Scheduler] --> P
  S --> R
  R --> C[Capture Worker]
  R --> M[Mail / Archive Worker]
  R --> D[Diff Worker]
  A --> T[Termon Service]
  S --> I[Ping Worker]
  C -->|SSH| J[Jump Server]
  T -->|SSH| J
  C -->|SSH| E[Network Devices]
  T -->|SSH| E
  J -->|SSH forwarding| E
  I -->|ICMP| E
  I -->|SSH fixed probe| J
  J -->|ICMP when supported| E
  C --> F[(Log Storage)]
  T --> F
  D --> F
  M --> F
  M -->|SMTP| SMTP[Internal Mail Relay]
```

### 2.1 技術スタック

React/TypeScript/Vite、Tailwind CSS、react-i18next、TanStack Query/Table、Monaco Diff、仮想スクロールログビューアー。BackendはPython/FastAPI、SQLAlchemy/Alembic、PostgreSQL、Redis/Celery、Celery BeatとDB連携。通常SSHはNetmiko/Paramiko、TermonはAsyncSSHを候補とする。LDAPクライアントはADの署名・チャネルバインディング方針に適合するものを実機検証で選定する。SMTPはPython標準ライブラリ。pytest/Vitest/Playwrightでテスト。依存バージョンは互換性検証後ロックし、SBOMを生成する。

### 2.2 コンテナとネットワーク

nginx、api、worker-capture、worker-mail、worker-system、worker-ping、scheduler、termon、postgres、redis。外部公開は443のみ（80リダイレクトは任意）。DB/Redisは外部公開禁止。接続先は管理対象CIDR、踏み台、内部DNS/NTP、LDAP/AD、SMTPに制限。Ping Worker以外にICMP用権限を付与しない。コンテナは非rootを原則とし、特権モードを禁止。DB、ログ、設定、秘密鍵は永続化する。

## 3. UI・操作仕様

| メニュー | 主な画面・操作 |
|---|---|
| Dashboard | Ping状態別件数、最終取得、実行中ジョブ、ストレージ、次回予定 |
| Devices | 検索、OS/拠点/グループ/Ping状態フィルタ、CSV入出力、手動Ping、手動SSHテスト |
| Log Capture | 対象選択、プロファイル/個別コマンド選択、実行前確認、進捗、キャンセル |
| History | デバイス・日時・ジョブ・コマンド・結果による検索、閲覧、ZIP、メール、削除 |
| Diff | 過去ログ2件選択、コマンド単位比較、ファイル比較、除外ルール、TXT/HTML出力 |
| Termon | 複数タブ、保存選択、接続状態、フィルタ、停止、保存済みログへのリンク |
| Schedule | 周期、対象、コマンド、通知、実行履歴 |
| Mail Jobs | 宛先、添付、サイズ、送信状態、再送 |
| Administration | デバイスグループ、コマンド、認証情報、踏み台、LDAP/AD、ユーザー/権限、監査、設定 |

ページネーションはサーバー側、初期50件。300台の一括選択は対象をサーバーで再解決し件数を確認する。言語・テーマはユーザー設定に保存。CLI原文は翻訳しない。日時はUTC保存、表示はAsia/Tokyo初期値。エラーコードは共通、表示メッセージは日英対応。

## 4. LDAP / Active Directory・権限

### 4.1 認証設定

管理者設定：有効/無効、接続先FQDN（主/副）、LDAPSまたはSTARTTLS、ポート、信頼CA、Base DN、ユーザー検索属性・フィルタ、グループ検索Base DN、読み取り専用Bind DN/秘密情報、タイムアウト、グループマッピング。平文Bind・証明書検証無効化・LDAP referralの無制限追従は禁止。ADはUPNまたはsAMAccountName、一般LDAPはuidを候補とする。検索値はLDAP用エスケープを適用。

ログイン：サービスアカウントでユーザーを一意に検索 → 利用者資格情報をTLS上で検証 → グループ取得 → ロールと機器アクセス範囲を算出 → サーバー側セッション発行。ユーザーのADパスワードは保存しない。グループ未割当は拒否。ADの入れ子グループは対応を必須とし、一般LDAPの方式はスキーマ依存の設定とする。ディレクトリ内の不変IDでユーザーを識別する。

LDAPS/STARTTLSの証明書とホスト名検証は必須。AD側のLDAP署名・チャネルバインディング要件を緩和せずに接続できることを受入条件とする。適合しない認証方式は使用不可。

### 4.2 ロール

| 操作 | Admin | Operator | Viewer | Auditor |
|---|---|---|---|---|
| 許可機器・ログ閲覧 | ○ | ○ | ○ | ○ |
| ログ取得・Termon・定期設定 | ○ | ○ | − | − |
| ZIP・ダウンロード・メール | ○ | ○ | − | − |
| Diff | ○ | ○ | ○ | ○ |
| 機器・認証情報・コマンド・設定管理 | ○ | − | − | − |
| 保存ログ削除 | ○ | − | − | − |
| 監査閲覧 | ○ | − | − | ○ |

ADグループ→ロールとデバイスグループを個別に設定。複数所属は許可の和集合、未付与は拒否。機密原本閲覧/外部持出しは別権限とする。全API、WebSocket、ZIP、メール、バックグラウンド実行で権限再検証。定期ジョブ所有者の無効化・権限喪失時は実行停止。

初期案：セッション無操作30分、最大8時間、グループ再確認5分。LDAP障害時は新規認証拒否、既存ディレクトリセッションは再確認失敗で失効。緊急用ローカルAdminは別ログイン経路、Argon2id、利用監査、接続元制限。LDAP障害でも復旧可能にするが、LDAP利用者のローカル認証への自動切替は禁止。

## 5. デバイス・SSH設計

### 5.1 デバイス属性

UUID、表示名、管理IP/FQDN、SSHポート、OS、型番、OSバージョン、シリアル、グループ、拠点、タグ、備考、有効フラグ、Credential ID、Jump ID、SSH Policy ID、Ping方式/有効フラグ、最終Ping、最終SSH取得結果。接続先一意性は経路ID＋正規化ホスト＋ポートで管理。同じIPでも異なる経路なら登録可能。CSVは秘密情報を含めず、登録前に検証とプレビューを行う。

### 5.2 SSH接続

直接またはOpenSSH互換踏み台1段のdirect-tcpipチャネル。機器と踏み台の資格情報・ホスト鍵を分離。踏み台はパスワード/鍵、機器はパスワード/鍵/必要時Enableを対応候補とする。Agent forwarding、対話式多段ssh、Telnetは禁止。ホスト鍵未登録/不一致は接続拒否、管理者が別経路で指紋確認して登録・更新する。接続終了時はチャネルとトンネルを必ず閉じる。

### 5.3 旧式SSH

初期値は安全な現行アルゴリズムのみ。旧式機器には管理者が機器単位で例外プロファイルを割当可能。許可するアルゴリズムは互換性試験で確定し、必要最小限の例外だけを指定。理由・承認者・期限・対象機器を保存し、画面に警告表示。全体設定の弱体化、暗黙のダウングレード、ホスト鍵検証の解除は禁止。SSHライブラリが未対応の旧方式は非対応と明記する。踏み台自体には現行SSHを要求する（提案）。

## 6. Ping死活監視

「定期確認なし」は定期SSH/TCPチェックなしと解釈し、最終要望に従い定期Pingを採用する。手動Pingも可能。管理者が全体/機器単位で定期Pingを無効化可能。

| 項目 | 初期値案 |
|---|---|
| 周期 | 60秒、対象を分散 |
| 1回の確認 | ICMP Echo 2回、応答待ち各1秒 |
| 同時プローブ | 全体20、踏み台ごと5 |
| Down判定 | 3周期連続で全応答なし |
| 復旧 | 1周期で1回以上応答 |
| Stale | 3周期以上新結果なし |
| 保存 | 最新状態と状態変化イベント（無期限、手動削除） |

状態：UNKNOWN、UP、DEGRADED（部分応答またはDown判定前の無応答）、DOWN（連続無応答）、STALE、PROBE_ERROR、DISABLED。踏み台障害/DNS障害/プローブ実行異常はPROBE_ERRORとして対象機器のDOWNと区別。RTT、送信・受信数、損失率、観測地点、時刻を保存する。Ping応答なしは機器停止を保証しない。SSH結果は別カラムで表示し、定期SSH接続は実施しない。

踏み台経由機器へのICMPはSSH TCP転送だけでは実行できない。以下から管理者が選択：Ubuntuから直接Ping、踏み台上の固定Pingプローブ（Linux/OpenSSH、事前承認された固定処理）、監視無効。踏み台側の任意シェル入力は禁止し、接続先を検証した上で固定プローブを使用する。踏み台が遠隔実行を許可しない場合は直接到達可能な機器以外を監視対象外とする。TCP確認に暗黙に置換しない。

Ping Workerは必要最小限のICMPソケット権限だけを利用。IPv4/IPv6対応。ブロードキャストや未登録宛先、任意のオプション入力は禁止。300台/60秒の処理能力は踏み台の認証・実行時間を含め負荷試験する。

## 7. コマンド・ベンダードライバー

Driver共通契約：connect、prepare_session、execute_registered、get_device_info、get_capabilities、start_monitor、stop_monitor、disconnect。セッション準備（ページング停止等）も管理されたOS別コマンドのみ。CLIのエラー、プロンプト、ページング、文字コード、出力打ち切りを検出する。設定モードに遷移しない。

| OS | バージョン取得例 | 設定取得例 |
|---|---|---|
| IOS/IOS-XE | show version | show running-config |
| IOS-XR | show version | show running-config |
| NX-OS | show version | show running-config |
| ASA | show version | show running-config |
| FortiOS | get system status | show full-configuration |
| PAN-OS | show system info | show config running |

コマンド例は正式対応保証ではない。OS版、権限、VDOM/VSYS等のコンテキストを実機検証し、初期版は登録済み単一管理コンテキストを前提とする。

プロファイル：Basic、Full Status、Config Backup、Interfaces、Routing、Hardware、System Logs、CPU/Memory、Security、Tech Support。コマンドにUUID、OS、表示名（日英）、実行文字列、timeout、出力上限、機密区分、定期実行可否、エラー検出ルール、版番号、承認状態を設定。プロファイルは順序付きコマンド参照。Adminのみ登録・承認。Operatorはプロファイルに加えて登録済みコマンドを追加/除外できる。重複IDは原則1回、順序はプロファイル→追加選択順。非対応機器は実行前に警告し対象別の実行計画を表示。空の計画は拒否する。

APIはコマンドIDと版のみ受付、任意CLI文字列は拒否。登録時も読み取り専用許可リストと機器側AAAを併用。Tech Supportは明示承認、定期実行禁止を初期値とする。実行時にコマンドの不変スナップショットを保存する。

## 8. ログ取得ジョブ

対象選択→権限/互換性/容量確認→不変実行計画作成→DBとOutboxに登録→Queue→機器単位Worker→ファイル確定→集計→ZIP/メール（任意）。HTTPは202を返す。ブラウザ終了後も継続する。

状態：PENDING、CONNECTING、RUNNING、SAVING、SUCCESS、PARTIAL、FAILED、CANCEL_REQUESTED、CANCELLED、INTERRUPTED。機器単位/コマンド単位の結果を記録し、一部成功時も取得済み出力を保存。キャンセルは協調的に行い、実行中CLIは安全に切断。再実行は新しいジョブとし元ジョブを参照する。

| 項目 | 初期値 |
|---|---|
| 同時取得 | 全体20、踏み台10、同一機器1 |
| Termon | 全体20、同一機器1（取得と別セッション） |
| SSH総上限 | 全体40、踏み台別総上限20（Ping用接続も計上、空き枠を優先配分） |
| 接続/認証タイムアウト | 15秒/20秒 |
| コマンドタイムアウト | 60秒、個別上書き可能 |
| 機器処理上限 | 900秒 |
| 出力上限 | 1機器100 MiB（初期案）、超過はPARTIAL/明示フラグ |
| 再試行 | 一時的接続失敗のみ1回、認証/ホスト鍵失敗はなし |

ジョブ間の公平性、期限付きロックとハートビート、重複配信対策、踏み台障害時のバックオフを実装。DBを状態の正とし、Redisは配送/イベント用途。クラッシュ後は実行中をINTERRUPTEDへ、未実行を再配送。出力が確定済みなら再実行せず整合性を回復する。DB停止時は新規開始禁止。

## 9. ファイル保存・履歴

1回の取得ジョブにつき1デバイス1個のUTF-8テキスト論理ファイル。コマンド別ログファイルは生成・永続化しない。DBにコマンド別の開始/終了時刻、状態、論理ファイル内UTF-8バイトオフセット/長さ、エラーを保持し、Diffに利用する。取得テキストの改行・空白は維持し、文字コード変換エラーは明記する。内部ではgzip可逆圧縮、ダウンロード時に.logへ復元。通信パケット原本を保存する仕様ではない。

```text
/data/captures/<device_uuid>/<YYYY>/<MM>/<job_uuid>.log.gz
/data/termon/<device_uuid>/<session_uuid>.log.gz
/data/tmp/<artifact_uuid>.tmp
```

```text
Jasmine Hub | Device Capture
Hostname: CORE-SW01
Device ID: <uuid>
Job ID: <uuid>
Platform: IOS-XE
Started: 2026-12-18T07:00:00Z
Profile version: 3
--- COMMAND: show version ---
<output>
--- COMMAND: show logging ---
<output>
--- RESULT: SUCCESS ---
```

区切り文字は表示用であり、解析はDBオフセットに依存する。ファイル一時書込→fsync→同一FS内atomic rename→DB確定。孤立ファイル・未確定レコードを再起動時照合。ハッシュは保存バイト列と論理内容双方を記録。ZIPはデバイス別ログ1個ずつとsummary.csv/manifest.jsonを含む。ZIP/Diff生成物は元ログと区別し、作業用一時ファイルは24時間で削除（提案）。

保存期限なし。取得ログ、保存を選んだTermonログを自動削除しない。Adminが件数/容量/対象を確認して明示削除、監査記録を残す。参照中/送信中のファイルは削除保留。削除後も機密出力を含まない最小メタデータを残す。バックアップからの消去は別途組織の保持方針に従う。

## 10. Diff

同一機器の異なる取得日時、異機器、コマンド単位、アップロードファイルを比較。Side-by-side/Unified、検索、変更行へ移動、TXT/HTML出力、メール添付。コマンドID/版とオフセットでセクションを対応付け、未取得/失敗は空の正常出力と区別する。生ログ比較を既定とし、空白、タイムスタンプ、カウンター、正規表現除外は明示選択。適用ルールと版、除外件数を結果に表示。元ログを変更しない。大容量比較はWorker処理、サイズ/時間制限と仮想スクロール。HTMLはエスケープし能動コンテンツを含めない。

## 11. Termon

SSHオンデマンドの読み取り専用ログ監視。入力可能なWeb SSHではない。開始時に保存する/しないを選択（既定は保存しない：提案）。保存なしは揮発バッファのみ、ディスク/Redis永続化/監査ログへの本文記録禁止。保存ありは1デバイス1セッション1ファイル、無期限・手動削除。保存なしを後から保存に変更する場合は新規セッションとして開始。

各DriverはSTREAM / POLLING / UNSUPPORTEDを返す。IOS/XEはterminal monitorを候補、XR/NX-OS/ASAはOS別検証、FortiOS/PAN-OSは既存ログの追尾または読取ポーリングを候補とする。設定変更・デバッグ有効化はしない。ポーリングは明示表示、欠落/重複の可能性を警告。検証できない方式はUNSUPPORTED。常時Syslogはないので停止中のログは取得保証しない。

初期値：20セッション、8時間上限、Keepalive30秒、ブラウザ切断後60秒、表示10,000行、再接続は手動。監視セッションは開始者の所有とし、許可済みユーザーのみ共有可能。保存設定は固定、停止は所有者/Adminのみ、最後の閲覧者切断で猶予後終了。Pauseは表示のみ、Clearは画面のみ。WebSocketは連番/欠落通知、再接続時は利用可能なバッファから復元。ANSI制御文字/危険な端末エスケープを無害化し、出力をHTMLとして解釈しない。

## 12. 定期取得

毎日/毎週/毎月/間隔/Cron、タイムゾーン、対象機器/グループ、プロファイル版と個別コマンド、通知条件、メール方式を指定。グループは実行時に解決し、権限再確認。コマンド版は登録時固定を既定（意図しない追加実行を防止）。承認された版への更新は明示操作。実行予定時刻＋schedule_idを一意キーとする。前回実行中ならスキップ、停止中の過去分を一斉実行しない。失敗も記録。前回成功ログとの自動Diffは任意。メール失敗でも取得成功状態は変更しない。

## 13. SMTP・メール送信

設定：内部SMTPホスト/ポート、STARTTLS/implicit TLS/明示的な平文リレー、認証なし/ユーザー・パスワード、信頼CA、From、許可宛先/ドメイン、最大メッセージサイズ（初期20 MB）、タイムアウト60秒、テスト送信。TLS証明書検証必須、平文では認証情報を送らない。秘密情報は暗号化。メールは履歴選択、取得後、保存Termon、Diff、定期取得から送信。To/CC、件名、本文、添付一覧、宛先グループ、サマリーを確認。

サイズ超過時は送信せず、ユーザーに次を選択させる：複数の独立ZIPに分割して複数メール、認証必須の内部ダウンロードURL、サマリーのみ、キャンセル。単一機器ファイルが制限を超える場合はURL/サマリー/キャンセルを選ぶ。MIMEエンコード後の全メールサイズを判定。定期/自動送信は作成時に超過時方針を事前指定、未指定ならNEEDS_ACTIONとして保留。内部URLは期限付き、ログインと現時点の権限を必須にする。

送信状態：PENDING、NEEDS_ACTION、SENDING、ACCEPTED、PARTIAL、FAILED、UNKNOWN、CANCELLED。SMTP受理は最終配信保証ではない。受理不明時は自動再送禁止、管理者/所有者が重複可能性を確認し再送。分割メールは各パートの結果を記録。宛先制限、ヘッダー改行対策、機密原本の送信権限、監査を必須とする。

## 14. データベース論理設計

UUID主キー、UTC timestamptz、FK、必要なUNIQUEと検索索引を付ける。秘密値は暗号化、APIでは返さない。

| テーブル | 主要属性・制約 |
|---|---|
| users / roles / permissions | external_id、provider、enabled、role code、permission code |
| user_roles / role_permissions | 各FKの組を一意 |
| ldap_settings / ldap_group_mappings | endpoint、TLS、bind secret ref、group immutable ID、role/group FK |
| user_group_access | user_id、group_id、組を一意 |
| devices / device_groups / device_group_members | 5章の属性、経路+host+port一意 |
| credentials / jump_servers | encrypted payload、接続上限、credential FK |
| ssh_host_keys / ssh_policies | 経路/機器識別、fingerprint、例外期限、承認 |
| device_status / ping_events | device_id、status、RTT、loss、vantage、observed_at |
| commands / command_versions | platform、approved、timeout、sensitive、immutable version |
| command_profiles / profile_versions / profile_commands | 順序付きcommand_version FK |
| jobs / job_tasks | owner、schedule_id、state、attempt、snapshot、heartbeat、時刻 |
| capture_outputs | task_id、command_version_id、status、offset、length、error |
| artifacts / artifact_devices | kind、path、hash、size、state、owner、関連device FK |
| schedules / schedule_targets | owner、timezone、cron、pinned versions、next_run、overlap policy |
| terminal_sessions / terminal_viewers | device、owner、save flag、capability、state、viewer FK |
| diff_results / diff_rules | source artifact IDs、rule version、status、artifact FK |
| smtp_settings / address_groups / address_group_members | TLS、secret ref、size limit、recipient policy |
| mail_jobs / mail_recipients / mail_attachments / mail_parts | owner、status、message ID、artifact FK、part result |
| audit_logs / system_settings / outbox | actor、action、resource、result、timestamp、event delivery state |

索引：jobs(created_at,state)、job_tasks(device_id,state)、artifacts(device_idは関連表経由,created_at)、ping_events(device_id,observed_at)、audit_logs(timestamp,actor)、schedules(next_run)。定期ジョブの予定時刻一意性、コマンド版一意性、同一機器の実行ロックをDB制約またはトランザクションで保証。

## 15. API契約（概要）

/api/v1、JSON、一覧はcursor/page、共通エラー {code,message,request_id,details}。401未認証、403権限不足、404非公開/不存在、409競合、422入力不正、503依存サービス障害。長時間処理は202とIDを返す。POSTジョブはIdempotency-Keyを受け付ける。

| Method | Path | 用途 |
|---|---|---|
| POST/GET | /auth/login, /auth/logout, /auth/me | 認証・セッション（meのみGET） |
| GET/POST/PATCH/DELETE | /devices[/{id}] | 一覧・登録・編集・無効化 |
| POST | /devices/import, /devices/{id}/ping, /devices/{id}/test | CSV、手動Ping、手動SSH |
| GET/POST/PATCH | /device-groups, /credentials, /jump-servers | 管理 |
| GET/POST | /commands, /command-profiles | コマンド版・プロファイル管理 |
| POST/GET | /jobs, /jobs/{id} | 実行・状態 |
| POST | /jobs/{id}/cancel, /jobs/{id}/retry | 停止・再実行 |
| GET | /captures, /artifacts/{id}/download | 履歴・取得 |
| DELETE | /artifacts/{id} | 明示削除（Admin） |
| POST | /archives, /diffs, /mail-jobs | 非同期生成・送信 |
| GET | /diffs/{id}, /mail-jobs/{id} | 結果 |
| POST | /mail-jobs/{id}/resolve, /mail-jobs/{id}/retry | 超過方式選択・再送 |
| POST | /terminal-sessions, /terminal-sessions/{id}/stop | Termon |
| GET/POST/PATCH/DELETE | /schedules[/{id}] | 定期取得 |
| GET/PUT | /settings/ldap, /settings/smtp | 管理者設定 |
| POST | /settings/ldap/test, /settings/smtp/test | テスト |
| GET | /audit-logs, /system/health | 監査・稼働状態 |

```json
{
  "device_ids": ["<device-uuid>"],
  "profile_version_id": "<profile-version-uuid>",
  "include_command_version_ids": [],
  "exclude_command_version_ids": [],
  "options": {"create_archive": true, "send_email": false}
}
```

WebSocket：/ws/jobs/{id}、/ws/terminal/{id}、/ws/notifications。認証、Origin検証、対象権限、セッション失効、連番、再接続、バックプレッシャー。任意CLI入力イベントを定義しない。

## 16. セキュリティ・監査

秘密情報は認証付き暗号化、マスターキーはDB外の制限付きファイルで管理、ローテーションと復元を設計。HTTPS、Secure/HttpOnly/SameSite Cookie、CSRF、ログインレート制限。対象IPの検証と送信先制限、DNS解決結果も検証。SSH/LDAP/SMTPの証明書・鍵検証。機密ログの通常表示はマスキング、原本アクセスは別権限。マスキングは完全な秘密除去を保証しないため機密ログを既定でメール不可とする。ログ/ZIPファイル名は安全化、CSV式注入、XSS、パストラバーサル、アップロード容量、正規表現DoSを防止。監査対象は認証、権限、機器・コマンド・例外設定変更、取得、閲覧/ダウンロード、削除、メール、Termon、バックアップ。秘密値やログ本文は監査に記録しない。監査はアプリ経由で追記専用とする。

## 17. 容量・性能・運用

推奨初期構成：8 vCPU、16 GB RAM、OS 100 GB、データ1 TB SSD、1GbE。300台×2 MB×2回/日=1.2 GB/日、438 GB/年（非圧縮）。圧縮後30%仮定で約131 GB/年。無期限保存のため容量は年々増加、Termon・一時ZIP・DB・バックアップは別途。拡張可能なデータボリュームを必須とする。使用率70%注意、85%警告、95%新規取得/保存Termon制限。空き容量を実行中も確認し、安全停止と部分ログ保存を行う。自動で元ログを消さない。

性能受入案：300台登録、20並列取得、20 Termon、10～20ユーザー、Ping60秒周期を組み合わせて負荷測定。機器応答時間を除く一覧API p95 2秒以内を目標、実測で調整。取得時間は20並列・1台30秒なら300台約7.5分の理論値。踏み台制限等で増加する。

## 18. オフライン導入・バックアップ

オンライン開発環境で固定バージョンのイメージをビルドし、署名/ハッシュ、SBOM、ライセンス、Ubuntu依存deb、Dockerイメージtar、Compose、install/upgrade/verify/backup/restore、日英マニュアルを搬入。オフライン起動時のpull/build、CDN、外部フォント、テレメトリ禁止。内部CAと内部DNS/NTPを利用。初期パスワード固定禁止。アップグレード前にDB/ログ/設定バックアップと移行検証。DB・ログの整合したスナップショット、暗号化鍵とTLS鍵の別保護バックアップ、復元テストを行う。RPO 24時間/RTO 4時間は暫定目標であり容量・設備に依存する。

## 19. テスト・受入条件

| ID | 必須受入条件 |
|---|---|
| T01 | AD/LDAP正常ログイン、未割当拒否、入れ子グループ、失効、障害時緊急Admin |
| T02 | 7 OSで登録済みコマンド取得、ページング・エラー・タイムアウト・権限不足処理 |
| T03 | 直接/踏み台パスワード・鍵、ホスト鍵不一致拒否、踏み台障害分類 |
| T04 | 旧式SSH例外が指定機器にだけ適用、期限切れ拒否、安全機器設定に影響なし |
| T05 | 300台Ping、Down/復旧/部分応答/観測不能/踏み台エラー、定期SSHなし |
| T06 | プロファイル＋個別選択、任意コマンドAPI拒否、実行計画不変 |
| T07 | 1台1ファイル、オフセットの整合、部分成功、ZIP、再起動後復旧 |
| T08 | Diffの正確性、欠落区別、除外ルール、悪意ある文字列の安全表示 |
| T09 | SMTP TLS、サイズ超過選択、分割、単体超過、受理不明、宛先拒否 |
| T10 | Termon保存有無、入力禁止、切断、共有権限、ポーリング表示、未対応OS |
| T11 | スケジュール重複防止、所有者失効、停止後の一斉実行なし |
| T12 | 無期限保持、手動削除監査、容量不足、参照中削除保留 |
| T13 | 全API/WS/ZIP/メールのグループ権限、CSRF/XSS/秘密情報非露出 |
| T14 | 外部ネット遮断状態で導入・起動・全UI利用、日英/テーマ切替 |
| T15 | DB/Redis/Worker障害復旧、バックアップ復元、300台複合負荷 |

実機未検証の機種・OSは対応済みと表示しない。モックテストと実機試験を区別し、対応マトリクスにOS版・認証方式・コマンド・Termon方式を記録する。

## 20. AI開発ロードマップ・規則

1. 基盤、DB、RBAC、LDAP/AD、日英UI、オフラインビルド。
2. デバイス、認証情報、踏み台、SSHホスト鍵、旧式SSHポリシー、Ping。
3. コマンド版管理、ジョブ、IOS/XEログ取得、1台1ファイル。
4. 残り5 OSのDriver実装、実機互換性マトリクス。
5. 履歴、ZIP、Diff、手動削除、容量制御。
6. SMTP、サイズ超過選択、送信履歴。
7. 定期実行、権限再確認、通知。
8. Termon、保存選択、OS別Capability。
9. 複合負荷・セキュリティ・復元試験、オフラインリリース。

AIは本書を仕様の正として参照し、変更時は設計変更記録を残す。各フェーズで実装・マイグレーション・単体/統合テスト・READMEを更新し、合格後に次へ進む。外部クラウド依存、自由CLI、設定変更、Syslog受信、Telnet、元ログ自動削除を追加しない。秘密情報や実機IPをテストコードに埋め込まない。

推奨リポジトリ：`backend/app/{api,models,schemas,drivers,services,workers,core}`、`frontend/src/{pages,components,hooks,services,i18n}`、`profiles/`、`tests/`、`migrations/`、`scripts/`、`deploy/`、`docs/`、`AGENTS.md`。

## 21. 設計判断・未検証事項

- 定期確認なしとPing死活監視の両指定は、定期SSHなし・定期Pingありとして整合させた。周期60秒は提案値。
- 踏み台先Pingは固定プローブ実行を許可するLinux/OpenSSHを想定。許可不可なら監視無効または直接経路が必要。
- LDAP/AD障害時の緊急ローカル管理者、Termon保存なし既定、定期コマンド版固定、Adminのみ削除は追加設計判断。
- LDAPグループ構成、ADセキュリティポリシー、対象機器OS版、旧式SSH互換性、Termon対応方式、SMTP実際のサイズ制限は現地検証が必要。
- 本書は基本設計であり、全APIのJSON Schema、物理DDL、機種別コマンド完全一覧、具体的依存バージョンは詳細設計/実装段階で確定する。コードの生成・実機テストは未実施。

## 22. 参考資料

- Microsoft Learn: LDAP signing overview — https://learn.microsoft.com/en-us/windows-server/identity/ad-ds/ldap-signing
- Microsoft Learn: LDAP channel binding — https://learn.microsoft.com/en-us/windows-server/identity/ad-ds/ldap-channel-binding
- Microsoft Learn: LDAPS certificate configuration — https://learn.microsoft.com/en-us/windows-server/identity/ad-ds/configure-ldap-signing-certificates
- iputils ping manual — https://man.archlinux.org/man/core/iputils/ping.8.en
