# 개발 환경 세팅

수업 자료(Reachy Mini 개발환경 setup)와 같은 방식이에요: **Python 3.12 + uv + reachy-mini[mujoco]**

## 1. 설치 (처음 한 번)

필요한 것: Git, [uv](https://docs.astral.sh/uv/)

```bash
git clone https://github.com/cloudbread0714/reachy-cooking-assistant.git
cd reachy-cooking-assistant
git config core.hooksPath .githooks
uv sync
cp .env.example .env        # Windows PowerShell: copy .env.example .env
```

`uv sync` 가 Python 3.12 가상환경(`.venv`)을 만들고 `pyproject.toml` + `uv.lock` 그대로 설치해요.
패키지를 추가할 때는 `uv add 패키지명` 을 쓰고 `pyproject.toml`, `uv.lock` 을 같이 커밋해요.

VS Code: `Ctrl+Shift+P` → Python: Select Interpreter → `.venv` 선택

## 2. API 키 (.env)

| 키 | 발급 | 용도 |
|---|---|---|
| `GEMINI_API_KEY` | [Google AI Studio](https://aistudio.google.com/) | LLM + 비전 |
| `GEMINI_MODEL` | AI Studio 에서 무료로 쓸 수 있는 Flash 모델명 | |
| `GROQ_API_KEY` | [console.groq.com](https://console.groq.com/) | STT (Whisper) |

- 개발할 때는 **각자 본인 키**를 써요. 무료 한도가 프로젝트 단위라서 하나를 같이 쓰면 금방 막혀요.
- `.env` 는 절대 커밋하지 않아요. 실수로 올렸으면 바로 키를 재발급해요.

## 3. 실행

**시뮬레이터 없이** (대부분의 개발은 이걸로 충분해요)

```bash
uv run main.py --no-robot
```

**시뮬레이터 연결** (터미널 2개)

| | Windows (PowerShell) | Mac |
|---|---|---|
| 터미널 1: 시뮬레이터 | `uv run reachy-mini-daemon --sim` | `uv run mjpython -m reachy_mini.daemon.app.main --sim` |
| 터미널 2: 로봇 | `uv run main.py` | `uv run main.py` |

MuJoCo 창에 로봇이 보이면 성공이에요. 시뮬레이터는 실행 중에 계속 켜둬야 해요.
`--scene minimal` 을 붙이면 테이블과 물체가 있는 장면이 나와요.

**테스트**

```bash
uv run pytest
```

**딥러닝 기능 (선택)**

설치 안 해도 앱은 예전처럼 돌아가요. 설치하면 아래 두 기능이 켜져요.

```bash
uv sync --group dl                                 # TensorFlow/Keras, sentence-transformers, Chroma (약 2GB)
```

- 레시피 의미 검색 (`rag/embedding.py`): ko-sbert 문장 임베딩 + Chroma 벡터 DB. 첫 실행 때 모델을 받아요 (약 440MB)
  - 평가: `uv run --group dl python -m rag.eval_semantic` (질문 100개, 키워드만 vs 하이브리드 Top-3 정확도, MRR)
- 재료 사진 분류 CNN (`vision/train_cnn.py`, `vision/classifier.py`): MobileNetV3Small 전이학습
  1. 사진 모으기 (둘 중 하나, 섞어도 됨)
     - 웹캠으로 직접: `uv run python -m vision.collect 간장` (스페이스바로 연속 촬영, 재료당 80~150장, 배경은 `없음`)
     - 예시 데이터: `uv run --group dl python -m vision.fetch_examples` (Wikimedia Commons 사진 + CLIP 으로 엉뚱한 사진 거름. 직접 보고 뺀 사진은 `vision/review.json` 에 적어 둬서 다시 받아도 안 들어감, 남는 건 주방 재료 53가지 + 배경)
  2. 학습: `uv run --group dl python -m vision.train_cnn` (비교용 `--arch scratch`, 교차검증 `--kfold 5`)
  3. 결과: `data/models/` 에 모델, 학습곡선, 혼동행렬, 정확도. 모델이 있으면 앱이 자동으로 씀
  4. CNN + LLM 평가: `uv run --group dl python -m vision.eval_hybrid` (CNN 이 못 맞힌 재료 10가지 사진 50장, Gemini 키 필요. 로컬 gemma3:4b 는 `--backend ollama`)
- 끄기: `.env` 에 `RAG_SEMANTIC=0` / `VISION_CNN=0`

**로컬 LLM (Ollama, 선택)**

설치돼 있으면 대화 LLM 으로 로컬 gemma3:4b 를 먼저 써요 (M4 맥북에서 텍스트 대답 약 1.3초, Gemini 무료는 약 7초).
없거나 오류가 나면 그 턴은 자동으로 Gemini 가 대답해서, 설치 안 해도 앱은 그대로 돌아가요.

```bash
brew install ollama          # Windows: https://ollama.com/download
ollama pull gemma3:4b        # 약 3.4GB, 사진도 볼 수 있는 모델
```

- Gemini 만 쓰기: `.env` 에 `LLM_BACKEND=gemini`
- 다른 로컬 모델: `.env` 에 `OLLAMA_MODEL=모델이름` (JSON 출력 모드를 지원해야 함. qwen3.5:4b 는 안 됨)

## 4. 문제 해결

- **"No Reachy Mini Audio ... found" / "Cannot change resolution of Mujoco simulated camera"**
  실제 로봇이 없어서 나오는 안내 메시지예요. 오류가 아니에요.
- **`ConnectionError: Auto connection: both localhost and remote attempts failed`**
  시뮬레이터(터미널 1)가 안 켜져 있어요.
- **Mac: `uv sync` 중 `pycairo` 빌드 실패**
  - `pkg-config not found` → `brew install pkgconf`
  - `Compiler cc cannot compile programs` / `tapi error: malformed file` → Command Line Tools SDK 문제예요.
    Xcode SDK 를 쓰도록 지정하고 다시 설치해요:
    ```bash
    export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
    export SDKROOT=$(xcrun --sdk macosx --show-sdk-path)
    uv sync
    ```
- **Mac: 시뮬레이터 실행 시 `ModuleNotFoundError: No module named 'gi'`**
  macOS 가 `.venv` 안의 `.pth` 파일에 숨김 표시를 붙여서 Python 이 GStreamer 경로를 못 읽는 문제예요.
  숨김 표시를 지우고 바로 실행해요. (숨김 표시가 다시 붙을 수 있어서 실행할 때마다 같이 써요)
  ```bash
  chflags nohidden .venv/lib/python3.12/site-packages/*.pth && .venv/bin/mjpython -m reachy_mini.daemon.app.main --sim
  ```
- **`websockets.exceptions.InvalidStatus: server rejected WebSocket connection: HTTP 400`**
  로봇 쪽 카메라·마이크 스트림에 연결하려다 생기는 오류예요. 우리는 PC 장치를 직접 써서
  `robot/connection.py` 에서 `ReachyMini(media_backend="no_media")` 로 꺼뒀어요.
- **카메라를 못 찾음 ("카메라가 안 보여")**
  - Mac: 시스템 설정 → 개인정보 보호 및 보안 → 카메라 → 사용하는 터미널(또는 VS Code) 허용
  - 외장 웹캠이면 `.env` 에 `CAMERA_INDEX=1`
  - 마지막으로 찍힌 사진은 `data/last_capture.jpg` 에서 확인
- **PowerShell 에서 스크립트 실행 권한 오류** → 관리자 PowerShell 에서 `Set-ExecutionPolicy RemoteSigned` (최초 1회)
