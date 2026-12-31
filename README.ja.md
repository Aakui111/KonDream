# KonDream · Windows 向け Live2D デスクトップマスコット

[简体中文](README.md) · [English](README.en.md) · **日本語**

**白上フブキ**や**大神ミオ**に話しかけると、選択した言語で返事が表示され、日本語の声で読み上げてくれます。もう一度聞きたいときは、吹き出しをクリックしてください。

キャラクターを切り替えると、部屋や声、画面の配色も変わります。衣装はキャラクターごとに保存されるので、次に起動したときも前回選んだ姿で会えます。

[Windows 版をダウンロード](https://github.com/xeefish/KonDream/releases) · [スクリーンショット一覧](README.md#实机预览) · [不具合を報告](https://github.com/xeefish/KonDream/issues)

| 白上フブキ | 大神ミオ |
| --- | --- |
| ![フブキとの会話](docs/preview/v1.1.0/fubuki-chat.png) | ![ミオとの会話](docs/preview/v1.1.0/mio-chat.png) |

## 日本語表示に切り替える

v1.1.2 の設定から更新を確認してください。タイムアウトした場合は [v1.1.3 の差分パッチ](https://github.com/xeefish/KonDream/releases/download/v1.1.3/KonDream-Lite-patch-v1.1.2-to-v1.1.3.zip) をダウンロードし、アプリを終了してバックアップを取ります。`KonDream.exe` と同じ階層に空のフォルダーを作成し、その中にパッチを展開して `应用补丁.cmd` を実行してください。

初回は右上の **设置**（設定）を開き、**界面语言**（表示言語）で **日本語** を選びます。表示を確認して **保存** を押すと、音声スタジオにも反映されます。Esc キーで変更を取り消せます。

表示言語は簡体字中国語・英語・日本語から選択でき、次回起動時にも引き継がれます。表示言語を変更しても、会話履歴や記憶の内容は変わりません。保存後のクラウドからの返事は選択した表示言語に切り替わります。音声は引き続き日本語です。

## はじめ方

1. [v1.1.1](https://github.com/xeefish/KonDream/releases/tag/v1.1.1) の分割ファイルを両方ダウンロードし、7-Zip で .zip.001 を展開します。[v1.1.2 パッチ](https://github.com/xeefish/KonDream/releases/tag/v1.1.2) を手動で適用し、その後 v1.1.3 に更新してください。
2. 書き込み可能なフォルダーに展開し、**KonDream.exe** を起動します。app と runtime は実行ファイルと同じ階層に置いてください。初回はミオの音声モデルを復元するため、少し時間がかかります。
3. **設定** で DeepSeek または Gemini を選び、ご自身の API キーを入力して保存します。会話の内容と関連する文脈は選択したサービスに送信され、利用料がかかる場合があります。音声は端末内で Irodori-TTS が合成します。
4. **キャラ** で相手を選び、左下の **衣装** で着替えます。**履歴** では過去の会話や記憶を確認できます。**音楽** とチャット上部のプレイヤーは連動しています。

Windows 10 / 11 x64 と WebView2 が必要です。対応する NVIDIA GPU では Rust/CUDA、CPU では INT8 を選べます。両方のキャラクターの声を使う場合は Rust/CUDA を推奨します。展開後に 13 GiB 以上の空き容量を確保してください。

## ソースから起動する

モデルの重み、Live2D モデル、Python 環境、推論に必要な実行ファイルは別途用意してください。[配置先と起動手順](README.md#从源码运行) および [キャラクター設定](pet_voice/characters.py) を確認し、準備ができたらリポジトリのルートで次のコマンドを実行します。

```powershell
# 初回のみオフライン言語判定ライブラリをインストール
.\.petservice\Scripts\python.exe -m pip install lingua-language-detector==2.1.1 wordfreq==3.1.1 lemminflect==0.2.3

.\.petservice\Scripts\python.exe -m pet_voice.server --chat --open
```

Windows のユニットテストはリポジトリのルートで実行します。

```powershell
.\.petservice\Scripts\python.exe -m unittest pet_voice.test_voice pet_voice.test_chat pet_voice.test_keystore pet_voice.test_bgm pet_voice.test_updater -v
```

### Linux / WSL2（実験的な音声なしブラウザモード）

Linux のソース起動では、音声推論を初期化せずローカルのブラウザー UI とチャットを提供します。このモードでは音声機能やモデルに依存する素材は利用できません。CUDA、PyTorch、pywebview、Windows WebView2 は不要です。Linux x86-64 と Python 3.12 を使用してください。

ユーザー提供の Linux Irodori/CUDA runtime の準備手順と検証範囲は [Linux runtime setup](docs/linux-runtime-setup.md) をご覧ください。変更点と検証結果は [Linux 移植の変更概要](docs/linux-port-change-summary.md) にまとめています。

リポジトリのルートで `setup-linux.sh` を実行して `.petservice` を初期化し、`requirements-linux.txt` に固定された依存関係をインストールします。セットアップスクリプトは新しい venv を作成した場合だけ、正規化したプロジェクトパスとランダムな nonce を含む所有権記録を書き込みます。既存の環境は上書きせず、所有権を確認できない環境はクリーンアップ時に保持します。

```bash
export HOME="$PWD/.cache/home" TMPDIR="$PWD/.cache/tmp"
export XDG_CACHE_HOME="$PWD/.cache/xdg" PIP_CACHE_DIR="$PWD/.cache/pip"
export UV_CACHE_DIR="$PWD/.cache/uv" PYTHONPYCACHEPREFIX="$PWD/.cache/pycache"
PYTHON_BIN=python3.12 ./setup-linux.sh
.petservice/bin/python -m pip install --cache-dir "$PIP_CACHE_DIR" -r requirements-linux.txt
./start.sh --no-open --port 8876
./start.sh --port 8876 --open
./stop.sh --port 8876
./test-linux.sh
tools/test_cleanup_linux_cache.sh
./clean-local.sh --dry-run
./clean-local.sh --confirm
```

`PYTHON_BIN` でセットアップに使う Python を指定でき、venv 作成前に Python 3.12 か検証されます。`./test-linux.sh` は `pet_voice.test_keystore` も実行し、Windows 専用の DPAPI テストは Linux で skip として報告します。`--no-open` はブラウザーを開かない指定（既定動作）で、`--open` は起動を要求します。`start.sh` は常に音声なしモードです。ログは `.cache/logs/` に保存されます。Linux の音声モニター TUI には音声対応サービスが必要です。`./start.sh` は常に音声なしモードで起動します。手動起動では `HOME`、`TMPDIR`/`TMP`/`TEMP`、`XDG_CACHE_HOME`、`XDG_CONFIG_HOME`、`XDG_DATA_HOME`、`PIP_CACHE_DIR`、`UV_CACHE_DIR`、`PYTHONPYCACHEPREFIX`、`PYTHONPATH` をプロジェクト内のパスに設定します。コピー可能なコマンドは runtime ガイドを参照してください。`tools/start_voice_tui.py` は `PET_VOICE_SERVICE_URL`（既定値 `http://127.0.0.1:8876`）で接続先を選び、`--port` は受け付けません。単独で起動する Rich monitor は `--port` を使用できます。ブラウザーからの起動処理は、`WAYLAND_DISPLAY` が示す稼働中の Wayland socket、または `DISPLAY` に対応するローカル X11 socket と、利用可能な terminal を確認します。どちらかがない場合、プロジェクト内環境を含む手動コマンドを HTTP 409 で返します。Linux の成功応答は `mode=launch-requested`、`confirmed_open=false` で、起動要求の送信のみを示し、terminal が表示されたことは確認しません。Windows の起動動作は変更されません。クリーンアップ前に実行中のサービスを停止してください。引数なし、または `--dry-run` の `./clean-local.sh` は削除せずプレビューだけを行います。`./clean-local.sh --confirm` を実行すると、まずプロジェクトパスの安全確認を通過した `.cache/{pip,uv,tmp,xdg,pycache,logs}` の内容を削除し、その後 `.petservice` を検証します。既存 venv の所有権を確認できない場合は削除を拒否して保持し、終了ステータス 1 を返すことがあります。先に完了したキャッシュやログの削除は取り消されません。`.cache/home` の対話履歴、設定、キー保存先と、その他のプロジェクトデータは保持します。

## ライセンスとクレジット

KonDream は非公式のファンプロジェクトです。[KonDream 非商用利用許諾契約 1.0](LICENSE) に基づき、非商用での利用・改変・無償再配布が可能です。再配布時には作者名とライセンス全文を残し、改変版には変更点を明記してください。商用利用には xeefish の事前の書面による許可が必要です。過去に MIT ライセンスで許諾された権利は引き続き有効です。

第三者のコード、モデル、キャラクター、画像、音楽にはそれぞれの利用条件が適用されます。[クレジットと第三者ライセンス](README.md#credits) もご確認ください。ライセンスの正文は中国語です。
