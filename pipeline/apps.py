from django.apps import AppConfig


class PipelineConfig(AppConfig):
    name = 'pipeline'
    verbose_name = '정보화사업 동향'

    def ready(self):
        # 웹 서버를 켤 때 요구사항 검색 색인(약 250MB)을 미리 읽어 둠: 안 하면 첫 'AI로 다듬기'가 12초쯤 더 걸림
        import sys
        import threading

        from django.conf import settings

        if "runserver" in sys.argv and settings.LLM_ENABLED:
            def warm():
                try:
                    from . import vectors
                    if vectors.count():
                        vectors._matrix()
                except Exception:
                    pass  # 미리 읽기는 덤: 실패해도 처음 쓸 때 읽음
            threading.Thread(target=warm, daemon=True, name="vector-warmup").start()
