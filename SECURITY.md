# 보안 점검표

`[x]` 는 코드·설정으로 적용하고 테스트(`pipeline/tests_security.py` 등)로 확인한 항목, `[ ]` 는 사람이 직접 해야 하는 항목입니다.

## 1. 로그인·세션
- [x] 모든 데이터 화면은 로그인 필요 (`@login_required`), 관리 화면은 관리자(staff)만 (`staff_required`, 일반 사용자 403)
- [x] 로그인 연속 5번 실패 시 15분 잠금 — 사번+접속 주소 단위 (`pipeline/auth.py`, 429 응답)
- [x] 로그인 성공 시 세션 키 교체(세션 고정 공격 방지), 성공하면 실패 횟수 초기화
- [x] 세션 유효시간 12시간, 사용 중에도 연장하지 않음 (`SESSION_HOURS` 로 조정)
- [x] 세션 쿠키 `HttpOnly`, `SameSite=Lax` / CSRF 쿠키 `HttpOnly`, `SameSite=Lax`
- [x] 로그아웃은 POST 만 허용(CSRF 보호), 세션 폐기
- [x] 로그인 후 이동(`next`)은 같은 사이트 주소만 허용 (Django 기본, 테스트로 확인)
- [x] 가입 신청은 비활성 계정으로 만들고 관리자 승인 후에만 로그인 가능, 정지 계정은 로그인 불가
- [x] 비밀번호 검증기 4종(길이·흔한 비번·숫자만·사번 유사) 사용, 비밀번호 변경 후에도 세션 유지하면서 이전 세션 해시 갱신
- [x] 로그인 오류 문구는 '사번/비밀번호/승인 전' 을 구분하지 않음 (계정 존재 여부 노출 방지)
- [x] Django 관리자(`/admin/`)·비밀번호 재설정 화면은 열지 않음

## 2. 요청·응답 보안
- [x] CSRF 보호 켬 (모든 POST 폼에 토큰, `csrf_exempt` 없음)
- [x] `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`
- [x] `ALLOWED_HOSTS` 는 `127.0.0.1`, `localhost` 만 (다른 주소는 `.env` 의 `DJANGO_ALLOWED_HOSTS`)
- [x] 업로드는 HWP·HWPX·PDF 만, 50MB 이하, 한 번에 10개까지
- [x] 템플릿의 `safe`/`mark_safe` 는 Django 자체 도움말과 검색어 강조(이스케이프 후 표시)에만 사용

## 3. 비밀값·데이터
- [x] `.env`(SECRET_KEY, 인증키), `*.sqlite3`(DB·백업·색인)는 `.gitignore` 로 git 제외
- [x] `SECRET_KEY` 가 없으면 서버가 시작되지 않음
- [ ] `.env` 파일을 본인 계정만 읽도록 폴더 권한 확인 (Windows: 폴더 속성 → 보안)
- [ ] `db.sqlite3` 와 백업(`db.sqlite3.bak-*`)을 공유 폴더·클라우드 동기화 폴더에 두지 않기. 오래된 백업은 정리
- [ ] 직원 퇴사·부서 이동 시 `/members/` 에서 계정 정지

## 4. HTTPS 로 다른 PC에 공개할 때 (지금은 이 PC 전용이라 꺼 둠)
- [x] `.env` 에 `DJANGO_HTTPS=1` 이면 세션·CSRF 쿠키 `Secure`, HTTPS 강제 이동, HSTS 1년 자동 적용
- [x] 프록시(nginx 등) 뒤라면 `DJANGO_BEHIND_PROXY=1` 도 추가
- [ ] `DJANGO_DEBUG=0` 으로 바꾸기 (켜 두면 오류 화면에 설정값이 보임)
- [ ] `DJANGO_ALLOWED_HOSTS` 에 실제 도메인 넣기
- [ ] `runserver` 대신 운영용 서버(waitress, gunicorn 등)와 정적 파일 서빙 구성
- [ ] 로그인 잠금은 서버 메모리에 저장되므로 서버를 여러 대로 늘리면 공유 캐시(Redis 등)로 교체
- [ ] 방화벽에서 필요한 포트만 열기

## 5. 정기 점검
- [ ] 분기마다 `.venv\Scripts\python -m pip list --outdated` 로 Django 등 보안 업데이트 확인
- [ ] 변경 후 `.venv\Scripts\python manage.py check --deploy` (HTTPS 설정을 켠 상태에서 경고 확인)
- [ ] `.venv\Scripts\python manage.py test pipeline.tests_security` 통과 확인

## 6. 알려진 한계
- 로그인 잠금 기록은 서버를 다시 켜면 사라집니다.
- 2단계 인증은 없습니다. 외부에 공개하기 전에 검토하세요.
- 같이 쓰기 화면은 주기적으로 서버에 묻는데, 세션을 연장하지는 않으므로 12시간 뒤에는 다시 로그인해야 합니다.
