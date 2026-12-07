"""분류 규칙 (분야·사업유형·기관유형). DB 없이 순수 함수로만 동작."""
from .rules import RULE_VERSION, classify, classify_biz_type, classify_fields, classify_org_type

__all__ = ["RULE_VERSION", "classify", "classify_fields", "classify_biz_type", "classify_org_type"]
