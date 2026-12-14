# 작업 안내

## Word 빈 서식 파일이 매일 지워짐 (복구 절차)

이 PC에서는 Word(docx) 서식 파일이 매일 지워진다 (보안 프로그램으로 추정, 확인은 안 됨).

Claude Code 를 시작하면 `.claude/settings.json` 의 SessionStart 훅이 자동으로 실행한다 (이 파일은 git 에 안 올라감).
세션 중에 또 지워질 수 있으므로 **테스트·Word 출력 전에도** 실행:

```
.venv/Scripts/python restore_docx.py
```

- 대상: `pipeline/rfp_template/default_docx.bak`(저장소 백업), `.venv` 안 python-docx 의 `templates/default.docx`
- `git status` 에 `D pipeline/rfp_template/default_docx.bak` 이 보이면 위 명령으로 되살린다. **이 삭제는 커밋하지 않는다** (`git add -A`·`git commit -a` 주의).
- 새 `.docx` 파일이 더 지워지면 `restore_docx.py` 에 대상을 추가한다.

## 그 밖

- 작업 규칙·현재 상태·할 일: `WORK_ORDER.md` (0장 작업 규칙)
