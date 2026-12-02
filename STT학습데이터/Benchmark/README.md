# STT 벤치마크

경복궁 해설 발화문 녹음 180개(U0001~U0180)로 STT 모델의 CER·용어 인식률·RTF를 잰다.

## 구성

| 파일 | 역할 |
|---|---|
| `prepare.py` | 엑셀·녹음 → `data/references.csv`, 사전(`data/hint_terms.txt`, `data/hints_by_location.json`, 그 문장을 뺀 위치별 사전 `data/hints_loo.json`), 16kHz WAV 캐시 |
| `metrics.py` | 정규화, CER, 용어 인식 판정 |
| `run_asr.py` | 로컬 모델(Whisper·Qwen3-ASR·Cohere Transcribe) 전사 (`--hint none\|location\|global\|loo`, Qwen 붕괴 방지 `--guard`, 실시간 후처리 `--post`) |
| `run_apple.py`, `apple_stt/` | Apple 음성인식(SpeechAnalyzer·SFSpeechRecognizer) 전사 |
| `run_transcribe.py` | Amazon Transcribe 스트리밍(서울 리전) 전사, 사용자 지정 어휘 생성 |
| `run_clova.py` | NAVER CLOVA Speech 장문 인식(sync) 전사, 요청별 키워드 부스팅(`--hint`, `--weight`). 키는 `~/.config/gungeum/clova.env`(`CLOVA_INVOKE_URL`, `CLOVA_SECRET`) |
| `evaluate.py` | `results/*.jsonl` → `summary.csv`, `per_utterance.csv`, `term_misses.csv` |
| `run_all.sh` | 로컬 모델·Apple 전체 실행 (`base` / `hint`) |
| `run_device.sh` | 집 장비(Z6 G4·Mac mini)에서 로컬 모델 실행 (`./run_device.sh <결과 폴더>`) |
| `webgpu/index.html`, `webgpu/serve.py` | 브라우저(WebGPU) 측정 페이지와 결과 수신 서버 |
| `devices_table.py` | 장비별 `summary.csv`를 `results_devices.csv` 한 표로 합침 |
| `postcorrect.py` | 후처리 사전(유사도 threshold 방식: Jaro-Winkler, 한국어 보정, 위치별·전체·그 문장을 뺀 사전) → `results_postcorrect/` (`python postcorrect.py && python evaluate.py results_postcorrect`) |
| `run_live.sh`, `compare_live.py` | 녹음 → STT → 후처리 실시간 재측정 → `results_live/`, 저장된 전사와 비교 `results_live/compare.csv` |
| `run_loo.sh` | 그 문장을 뺀 사전(Whisper·Qwen3-ASR)과 Qwen3-ASR 붕괴 방지 조건 측정 → `results/*+loo*.jsonl`, `*-guard.jsonl` |
| `charts.py` | 보고서 그래프 (`report_assets/term_recall.png`, `latency_paths.png`, `postcorrect_threshold.png`) |
| `make_pdf.py` | 보고서 Markdown → PDF (Chrome 헤드리스, `python make_pdf.py <보고서.md>`, 짧은 보고서는 `--flow`로 장마다 새 쪽을 넘기지 않음) |
| `STT_벤치마크_결과보고서.md` / `.pdf` | 결과 보고서 v1 (MacBook Pro 기준) |
| `STT_벤치마크_결과보고서_v2.md` / `.pdf` | 결과 보고서 v2 (핸드폰에서 쓰는 경로별·장비별) |
| `rename_log.csv` | 녹음 파일명 정리 전후 대응표 |
| `slm_correct_eval.py` | 받아쓰기 → 서버 교정(gunggeum-be `postcorrect`) → 언어 모델 보정 단계별 측정, 두 순서(교정→언어 모델, 언어 모델→교정). 언어 모델은 llama-server(LFM3 1.7B), Claude API(`--claude claude-haiku-5-5`, 키는 `~/.config/gungeum/anthropic.env`) 또는 OpenAI API(`--openai gpt-6-luna`, 키는 `~/.config/gungeum/openai.env`). 출력 형식 강제 `--force-format`. 저장된 Transcribe 결과(조용함·소음 7조건·현장 녹음 `results_slm/field_transcribe_20261109.jsonl`)를 씀 → `results_slm/` |
| `STT_주간보고_멘토피드백_단계별보정.md` / `.pdf` | 11/20 멘토 피드백 대응 주간 보고 (단어집 발음 표기 검수, 단계별 보정 시험) |
| `subtitle_translate_eval.py`, `notice_translate_eval.py` | 해설 300문장·공지 30개를 백엔드 번역 코드로 번역해 용어 표기를 잼. `--tag`로 결과 이름을 나눔 (`_pr19`·`_pr20`·`_split` → `results_translate/`, `results_notice/`) |
| `verb_term_eval.py`, `notice_verb_eval.py` | 용어가 '하다·되다'와 붙어 동사로 쓰일 때 감싸지 않으면 나아지는지 (해설·공지) → `results_translate/verbterm_raw.jsonl`, `results_notice/verb_raw.jsonl` |
| `notice_head_eval.py` | 공지 첫머리 용어가 번역문에서 떨어지는 원인 (원문 그대로 / 서버 방식 / '의' 넣기) → `results_notice/head_raw.jsonl` |
| `luna_translate_eval.py` | GPT-6 Luna로 자막 번역: 교정+번역 한 번(`--mode once`) / 서버 용어 고정 코드 안에서 번역만(`--mode wrap`). 용어 표기·한글이 남은 문장·시간 → `results_luna_translate/` (`--report`는 과금 없이 채점만) |
| `STT_주간보고_보정모델비교_공지번역.md` / `.pdf` | 받아쓰기 보정 모델 비교(LFM3·Haiku 5.5·GPT-6 Luna), 공지 자동 번역 개선, 번역 용어 표 정비 |
| `STT_Luna_자막번역_시험_보고서.md` / `.pdf` | GPT-6 Luna가 Amazon Translate를 대신할 수 있는지 (용어 표기·잘못 나온 번역·요금) |
| `translate_general/` | 12/1 자막 번역 원인·해결 측정 (아래 표). 과금하는 스크립트는 결과를 한 건마다 저장하고 다시 돌리면 이어 함 |

## 자막 번역 원인·해결 측정 (`translate_general/`, 2026-12-01)

번역 뜻을 Sonnet이 문장마다 채점(`judge/RUBRIC.md`: 맞음·조금 어긋남·틀림, 틀린 곳 종류)해 지금 서비스(Translate + 용어 감싸기)와 Luna 번역을 견줌.
결론: 용어 감싸기는 그대로 두고 번역기만 GPT-6 Luna(빠른 처리)로 바꾸면 해설 300문장 뜻 맞음 영어 168 → 291, 태국어 154 → 281
(→ `gunggeum_stt/luna_translate.py`).

| 파일 | 역할 |
|---|---|
| `src300.jsonl`, `split.json`, `make_src.py` | 해설 300문장과 위치별 다듬기용(tune)·채점용(score) 나누기 |
| `pilot_*.jsonl`, `batch_variants_*.jsonl`, `batch_new_*.jsonl`, `ids_variants_*.txt`, `check_eval.py` | 일반화 확인용 평가 문장(말투를 바꾼 문장, 처음 보는 이름이 든 문장)과 검사 |
| `baseline.py`, `baseline_report.py`, `judge/` | 기준선: 300문장 × 영어·태국어를 Translate 그대로 / 지금 서비스로 번역하고 채점 → `results/baseline300*` |
| `ntag_test.py` | 용어를 한국어 그대로 두고 번호 표시만 붙이는 시험 (Translate가 표시를 엉뚱한 낱말에 붙여 실패) → `results/ntag_test.jsonl` |
| `luna_compare_report.py`, `judge_luna/` | 지금 서비스 대 Luna 번역(11/27 `results_luna_translate/ref300_*_wrap_raw.jsonl`) 채점 → `results/luna_compare_summary.md` |
| `fast_test.py` | OpenAI 빠른 처리(`service_tier="fast"`) 대 일반 처리 지연 → `results/fast_test*.jsonl` |
| `e2e_fast.py`, `judge_e2e/` | 조용한 녹음 180문장에서 Luna 교정과 Luna 번역을 빠른 처리로 동시에 부르고, 교정이 문장을 바꾸면 Translate. 교정 오류율·시간·자막 채점 → `results/e2e_fast_quiet.jsonl` |
| `gen_test.py`, `gen_report.py`, `judge_gen/` | 일반화 확인 (12/2): 다듬을 때 보지 않은 채점용 107문장(말투 변형 67 + 처음 보는 이름 40) × 영어·태국어를 지금 서비스와 `luna_translate` 그대로(2초 한도·코드 검사, None 이면 Translate)로 번역하고 순서를 섞어 채점. Luna가 더 나은 문장 영어 46·태국어 55, 더 나쁜 문장 0 → `results/gen_test.jsonl`, `results/gen_test_summary.md`. 이때 `be_api`의 용어표는 '유구' 태국어 표기를 고치기 전 것 |
| `ctx_eval.py`, `score_ctx.py` | (실패) Luna 교정 호출이 번역기용 한국어도 함께 내는 방식 — 교정 악화·3초 초과 → `results/cer_quiet.jsonl` |
| `nova_step1.py` | (실패) Bedrock Nova Micro 맥락 번역 — 태국어에 한글이 섞임 → `results/nova_*` |

스크립트는 백엔드 번역 코드 사본 `translate_general/be_api/`를 불러 씀(저장소에 넣지 않음). 만드는 법:
`git -C <gunggeum-be> archive 131bf48 api/app api/data api/vendor | tar -x -C translate_general/be_api --strip-components=1`
뒤 `cp gunggeum_stt/data/translate_terms.csv translate_general/be_api/data/`.
OpenAI 키는 `~/.config/gungeum/openai.env`, AWS는 팀 계정 프로필.

## 실행

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python "transformers>=5.13.0" torch torchaudio mlx-whisper soundfile numpy librosa accelerate sentencepiece openpyxl amazon-transcribe boto3 matplotlib markdown
caffeinate -dims ./run_all.sh base        # 사전 없음
caffeinate -dims ./run_all.sh hint        # 위치별·전체 사전
.venv/bin/python run_transcribe.py        # AWS 자격 증명 필요
.venv/bin/python run_transcribe.py --create-vocab global && .venv/bin/python run_transcribe.py --vocab global
.venv/bin/python run_transcribe.py --create-vocab location && .venv/bin/python run_transcribe.py --vocab location
.venv/bin/python evaluate.py
.venv/bin/python charts.py && .venv/bin/python make_pdf.py
```

`.cache/`(16kHz WAV, Apple 측정 앱)는 실행할 때 자동으로 다시 만들어진다.

### 집 장비·브라우저

```bash
# 집 장비: 코드·data·.cache/wav16k를 복사한 뒤 (Linux는 faster-whisper, nvidia-cublas-cu12, nvidia-cudnn-cu12 추가 설치)
./run_device.sh results_z6g4          # macOS는 caffeinate -dims ./run_device.sh results_macmini
# 브라우저: 서버를 띄우고 http://localhost:8765/webgpu/index.html?hint=location&guard&autorun
.venv/bin/python webgpu/serve.py 8765 results_webgpu
# 결과 폴더마다 집계 → 장비 비교표
.venv/bin/python evaluate.py results_z6g4 && .venv/bin/python devices_table.py
```

측정 페이지 쿼리: `model`(onnx-community 저장소), `enc`/`dec`(dtype), `hint=location`, `guard`(반복 방지), `nocache`, `limit`, `name`.

Cohere Transcribe는 Hugging Face에서 약관 동의(자동 승인)가 필요하다.

## 측정 규칙

- **CER**: 공백·문장부호를 빼고 글자 단위 편집 거리 / 정답 글자 수(전체 합산). 숫자는 양쪽 모두 한자어 읽기로 바꾼 뒤 비교한다(1395년 = 천삼백구십오년). `CER_원문`은 숫자 변환 없이 잰 값.
- **용어 인식률**: 엑셀의 `포함 용어`·`포함 전각명` 중 정답 문장에 실제로 나온 표기가 전사 결과에 그대로 나왔는지(표기 변형 중 하나라도 일치하면 인식).
- **RTF**: 처리 시간 합 / 오디오 길이 합. 모델 로딩은 빼고, 첫 파일 1회 워밍업 후 잰다. **지연**은 발화 하나를 넣고 텍스트를 받기까지 걸린 시간.
- 측정 기기: MacBook Pro M1 Max 32GB, macOS 27. Transcribe는 네트워크 왕복·연결 시간이 포함된다.

## 데이터 메모

- `Data/U0061~U0090`의 U0061~U0069 파일에는 U0060~U0068 문장이 녹음되어 있다(U0069 문장은 녹음 없음). `prepare.py`의 `AUDIO_TEXT_OVERRIDE`로 실제 녹음 문장과 비교한다.
- `Data/U0121~U0150`은 원래 `새로운 녹음 122~151`이었고 1씩 당겨 U0121~U0150으로 바꿨다.
