from django.apps import AppConfig


class PipelineConfig(AppConfig):
    name = 'pipeline'
    verbose_name = '정보화사업 동향'

    def ready(self):
        # 웹 서버를 켤 때 요구사항 검색 색인(약 250MB)을 미리 읽어 둠: 안 하면 첫 'AI로 다듬기'가 12초쯤 더 걸림
        import sys
        import threading

        from django.conf import settings

        if "runserver" not in sys.argv:
            return

        def warm():
            # 초안 요구사항 화면의 자동 채우기(비슷한 요구사항 찾기)용 색인 — 안 하면 첫 화면이 몇 초 더 걸림
            try:
                from . import style
                style.warm_req_index()
            except Exception:
                pass  # 미리 읽기는 덤: 실패해도 처음 쓸 때 만듦
            if settings.LLM_ENABLED:
                try:
                    from . import vectors
                    if vectors.count():
                        vectors._matrix()
                except Exception:
                    pass
        threading.Thread(target=warm, daemon=True, name="warmup").start()
