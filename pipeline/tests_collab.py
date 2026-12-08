"""초안 공동 작성: 권한, 공유 인원 제한, 충돌 처리, 번호 겹침, 접속 표시·변경 감지"""
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase

from . import views
from .models import Draft, DraftItem, DraftMember
from .tests import StaffMixin


class CollabBase(StaffMixin, TestCase):
    """self.user(+self.client)가 작성자. editor / viewer / stranger 는 각자 로그인한 클라이언트"""

    def setUp(self):
        super().setUp()
        cache.clear()
        self.draft = Draft.objects.create(owner=self.user, title="공유 초안", system="ERP")
        self.item = DraftItem.objects.create(draft=self.draft, seq=1, category="SFR", name="결재선", detail="세부")
        self.editor, self.ec = self.login("editor1")
        self.viewer, self.vc = self.login("viewer1")
        self.stranger, self.sc = self.login("stranger1")
        DraftMember.objects.create(draft=self.draft, user=self.editor, role="editor")
        DraftMember.objects.create(draft=self.draft, user=self.viewer, role="viewer")

    def login(self, name):
        u = User.objects.create_user(name, password="pw-test-only")
        c = Client()
        c.force_login(u)
        return u, c

    def url(self, tail=""):
        return f"/drafts/{self.draft.pk}/{tail}"

    def item_url(self, tail=""):
        return f"/drafts/{self.draft.pk}/items/{self.item.pk}/{tail}"

    def item_post(self, client, **kw):
        data = {"category": "SFR", "name": "결재선", "actions": "", "detail": "세부", **kw}
        return client.post(self.item_url(), data)


class RoleTests(CollabBase):
    def test_stranger_sees_nothing(self):
        for tail in ("", "export.xlsx", "gaps/", "live/", "share/", "edit/", "items/new/"):
            self.assertEqual(self.sc.get(self.url(tail)).status_code, 404, tail)
        self.assertEqual(self.sc.post(self.url("autofill/"), {}).status_code, 404)

    def test_viewer_can_read_not_write(self):
        for tail in ("", "export.xlsx", "gaps/", "live/"):
            self.assertEqual(self.vc.get(self.url(tail)).status_code, 200, tail)
        for tail in ("edit/", "items/new/", "share/"):
            self.assertEqual(self.vc.get(self.url(tail)).status_code, 403, tail)
        self.assertEqual(self.item_post(self.vc, name="바꿈").status_code, 403)
        self.assertEqual(self.vc.post(self.item_url("delete/")).status_code, 403)
        self.assertEqual(self.vc.post(self.url("gaps/"), {"dismiss": "x"}).status_code, 403)
        self.assertEqual(self.vc.post(self.url("autofill/"), {"name": "a"}).status_code, 403)
        self.item.refresh_from_db()
        self.assertEqual(self.item.name, "결재선")

    def test_viewer_page_hides_edit_buttons(self):
        h = self.vc.get(self.url()).content.decode()
        self.assertNotIn("요구사항 추가", h)
        self.assertNotIn("/delete/", h)
        self.assertIn("보기 전용", h)
        self.assertNotIn("공동 작성 설정", h)

    def test_editor_can_edit_but_not_share(self):
        self.assertEqual(self.ec.get(self.url("items/new/")).status_code, 200)
        self.assertEqual(self.ec.get(self.url("share/")).status_code, 403)
        self.assertEqual(self.item_post(self.ec, name="바꿈").status_code, 302)
        self.item.refresh_from_db()
        self.assertEqual((self.item.name, self.item.last_editor), ("바꿈", self.editor))

    def test_editing_draft_info_keeps_owner(self):
        r = self.ec.post(self.url("edit/"), {"title": "새 제목", "system": "ERP"})
        self.assertEqual(r.status_code, 302)
        self.draft.refresh_from_db()
        self.assertEqual((self.draft.title, self.draft.owner), ("새 제목", self.user))

    def test_lists_include_shared_drafts(self):
        h = self.ec.get("/drafts/").content.decode()
        self.assertIn("공유 초안", h)
        self.assertIn("편집자", h)
        self.assertIn("공유 초안", self.vc.get("/drafts/").content.decode())
        self.assertNotIn("공유 초안", self.sc.get("/drafts/").content.decode())
        self.assertIn("공유 초안", self.ec.get("/").content.decode())


class ShareTests(CollabBase):
    def setUp(self):
        super().setUp()
        DraftMember.objects.filter(user=self.viewer).delete()  # 작성자 + 편집자 1명 = 2명

    def add(self, username, role="editor"):
        return self.client.post(self.url("share/"), {"action": "add", "username": username, "role": role}, follow=True)

    def test_limit_is_four_including_owner(self):
        for n in ("p1", "p2"):
            User.objects.create_user(n, password="x")
        User.objects.create_user("p3", password="x")
        self.assertContains(self.add("p1"), "p1님을 편집자(으)로 추가했습니다")
        self.assertContains(self.add("p2", "viewer"), "p2님을 보기 전용(으)로 추가했습니다")
        self.assertEqual(self.draft.members.count(), 3)  # 작성자 + 3명 = 4명
        self.assertContains(self.add("p3"), "최대 4명까지")
        self.assertEqual(self.draft.members.count(), 3)

    def test_rejects_bad_targets(self):
        User.objects.create_user("off", password="x", is_active=False)
        self.assertContains(self.add("nobody"), "승인된 계정이 없습니다")
        self.assertContains(self.add("off"), "승인된 계정이 없습니다")
        self.assertContains(self.add(self.user.username), "이미 이 초안에 참여")
        self.assertContains(self.add("editor1"), "이미 추가되어 있습니다")
        self.assertContains(self.add(""), "사번이나 이름을 입력")

    def test_change_role_and_remove(self):
        m = self.draft.members.get(user=self.editor)
        self.client.post(self.url("share/"), {"action": "role", "member": m.pk, "role": "viewer"})
        m.refresh_from_db()
        self.assertEqual(m.role, "viewer")
        self.assertEqual(self.item_post(self.ec, name="안 됨").status_code, 403)
        self.client.post(self.url("share/"), {"action": "remove", "member": m.pk})
        self.assertFalse(self.draft.members.filter(pk=m.pk).exists())
        self.assertEqual(self.ec.get(self.url()).status_code, 404)

    def test_other_drafts_members_cannot_be_touched(self):
        other = Draft.objects.create(owner=self.stranger, title="남의 초안")
        om = DraftMember.objects.create(draft=other, user=self.editor, role="editor")
        self.client.post(self.url("share/"), {"action": "remove", "member": om.pk})
        self.assertTrue(DraftMember.objects.filter(pk=om.pk).exists())


class ConflictTests(CollabBase):
    def test_second_saver_gets_conflict_and_keeps_text(self):
        h = self.ec.get(self.item_url()).content.decode()
        self.assertIn('name="base_rev" value="0"', h)
        # 작성자가 먼저 저장
        self.assertEqual(self.item_post(self.client, name="작성자 수정", detail="작성자 세부").status_code, 302)
        self.item.refresh_from_db()
        self.assertEqual(self.item.rev, 1)
        # 편집자는 rev 0 을 보고 있었음 → 충돌, 저장 안 됨, 입력한 글은 화면에 남음
        r = self.item_post(self.ec, name="편집자 수정", detail="편집자 세부", base_rev="0")
        self.assertEqual(r.status_code, 409)
        h = r.content.decode()
        self.assertIn("먼저 저장했습니다", h)
        self.assertIn("편집자 세부", h)      # 내가 입력한 글
        self.assertIn("작성자 세부", h)      # 상대가 저장한 글
        self.assertIn('name="base_rev" value="1"', h)  # 한 번 더 저장하면 덮어쓰기
        self.item.refresh_from_db()
        self.assertEqual((self.item.name, self.item.rev), ("작성자 수정", 1))
        # 확인하고 다시 저장 → 덮어씀
        r = self.item_post(self.ec, name="편집자 수정", detail="편집자 세부", base_rev="1")
        self.assertEqual(r.status_code, 302)
        self.item.refresh_from_db()
        self.assertEqual((self.item.name, self.item.rev, self.item.last_editor), ("편집자 수정", 2, self.editor))

    def test_missing_base_rev_still_saves(self):
        self.assertEqual(self.item_post(self.client, name="그냥 저장").status_code, 302)

    def test_deleted_meanwhile_keeps_text_and_offers_new(self):
        self.client.post(self.item_url("delete/"))
        r = self.item_post(self.ec, name="살릴 글", detail="입력한 세부", base_rev="0")
        self.assertEqual(r.status_code, 409)
        h = r.content.decode()
        self.assertIn("삭제했습니다", h)
        self.assertIn("입력한 세부", h)
        self.assertIn(f'action="/drafts/{self.draft.pk}/items/new/"', h)
        self.assertEqual(self.draft.items.count(), 0)  # 묻기 전에는 새로 만들지 않음
        r = self.ec.post(self.url("items/new/"), {"category": "SFR", "name": "살릴 글", "detail": "입력한 세부"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.draft.items.get().name, "살릴 글")

    def test_seq_clash_is_retried(self):
        it = DraftItem(draft=self.draft, category="SFR", name="동시에 추가", detail="x")
        with mock.patch.object(views, "_next_seq", side_effect=[1, 2]) as m:  # 1 은 이미 사용 중
            state, _ = views._commit_item(self.draft, it, None, 0)
        self.assertEqual((state, it.seq, m.call_count), ("ok", 2, 2))

    def test_concurrent_adds_get_distinct_numbers(self):
        for c in (self.client, self.ec):
            r = c.post(self.url("items/new/"), {"category": "SFR", "name": "추가", "detail": "x"})
            self.assertEqual(r.status_code, 302)
        seqs = sorted(self.draft.items.filter(category="SFR").values_list("seq", flat=True))
        self.assertEqual(seqs, [1, 2, 3])


class LiveTests(CollabBase):
    def live(self, client, item=None):
        r = client.get(self.url("live/") + (f"?item={item}" if item else ""))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Cache-Control"], "no-store")
        return r.json()

    def test_presence_shows_other_people_only(self):
        self.assertEqual(self.live(self.client)["others"], [])
        self.live(self.ec, self.item.pk)
        d = self.live(self.client)
        self.assertEqual(d["others"], [{"name": "editor1", "item": self.item.pk}])
        self.assertEqual(self.live(self.ec, self.item.pk)["others"], [{"name": "staff1", "item": None}])

    def test_signature_changes_when_items_change(self):
        first = self.live(self.client)["sig"]
        self.assertEqual(self.live(self.ec)["sig"], first)
        self.item_post(self.ec, name="바꿈")
        second = self.live(self.client)["sig"]
        self.assertNotEqual(first, second)
        self.ec.post(self.url("items/new/"), {"category": "SFR", "name": "새 항목", "detail": "x"})
        self.assertNotEqual(self.live(self.client)["sig"], second)

    def test_item_rev_and_deleted_flag(self):
        self.item_post(self.ec, name="바꿈")
        d = self.live(self.client, self.item.pk)
        self.assertEqual(d["item"], {"rev": 1, "editor": "editor1"})
        self.ec.post(self.item_url("delete/"))
        self.assertEqual(self.live(self.client, self.item.pk)["item"], {"deleted": True})

    def test_signature_in_page_matches_first_poll(self):
        h = self.client.get(self.url()).content.decode()
        sig = self.live(self.client)["sig"]
        self.assertIn(f'data-sig="{sig}"', h)  # 처음 열었을 때 '바뀌었다'고 잘못 알리지 않음

    def test_role_reported_and_revoked(self):
        self.assertEqual(self.live(self.vc)["role"], "viewer")
        self.draft.members.filter(user=self.viewer).delete()
        self.assertEqual(self.vc.get(self.url("live/")).status_code, 404)

    def test_bar_hidden_for_solo_draft(self):
        solo = Draft.objects.create(owner=self.user, title="혼자 쓰는 초안")
        h = self.client.get(f"/drafts/{solo.pk}/").content.decode()
        self.assertRegex(h, r'<div id="collab" class="collab-bar" hidden')
        h = self.client.get(self.url()).content.decode()
        self.assertNotRegex(h, r'<div id="collab" class="collab-bar" hidden')


class ShareByNameTests(CollabBase):
    def add(self, q):
        DraftMember.objects.filter(user=self.stranger).delete()
        return self.client.post(self.url("share/"), {"action": "add", "username": q, "role": "viewer"}, follow=True)

    def test_add_by_name_and_by_number(self):
        self.stranger.first_name = "김하늘"
        self.stranger.save()
        self.draft.members.filter(user=self.viewer).delete()  # 자리 확보
        self.assertTrue(self.add("김하늘").status_code == 200)
        self.assertTrue(DraftMember.objects.filter(draft=self.draft, user=self.stranger).exists())
        DraftMember.objects.filter(user=self.stranger).delete()
        self.add("stranger1")
        self.assertTrue(DraftMember.objects.filter(draft=self.draft, user=self.stranger).exists())

    def test_partial_name_and_ambiguous(self):
        self.draft.members.filter(user=self.viewer).delete()
        self.stranger.first_name = "김하늘"
        self.stranger.save()
        self.viewer.first_name = "김바다"
        self.viewer.save()
        r = self.add("김")
        self.assertContains(r, "여러 명")
        self.assertFalse(DraftMember.objects.filter(user=self.stranger).exists())
        self.add("하늘")
        self.assertTrue(DraftMember.objects.filter(user=self.stranger).exists())
