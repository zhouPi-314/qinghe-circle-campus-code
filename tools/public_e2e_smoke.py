"""公网多角色闭环验收。

脚本只访问公开站点，不连接数据库，也不读取服务器文件。账号配置由
QINGHE_PUBLIC_E2E_CONFIG 提供，真实密码不得写入仓库或日志。
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import UTC, datetime, timedelta
from typing import Any

from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright

BASE_URL = "https://qinghecircle.dpdns.org"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


class PublicE2E:
    def __init__(
        self,
        config: dict[str, Any],
        *,
        browser: Browser,
        headless: bool,
    ) -> None:
        self.config = config
        self.browser = browser
        self.headless = headless
        self.base_url = str(config.get("base_url") or BASE_URL).rstrip("/")
        self.school_name = str(config["school_name"])
        self.contexts: list[BrowserContext] = []
        self.run_id = datetime.now(UTC).strftime("%m%d%H%M%S")

    def context(self) -> tuple[BrowserContext, Page]:
        context = self.browser.new_context(
            locale="zh-CN",
            viewport={"width": 1280, "height": 900},
            ignore_https_errors=False,
        )
        context.set_default_timeout(30_000)
        page = context.new_page()
        page.set_default_timeout(30_000)
        page.set_default_navigation_timeout(45_000)
        self.contexts.append(context)
        return context, page

    def login(
        self,
        account: dict[str, str],
        *,
        role: str,
        student: bool,
    ) -> Page:
        _, page = self.context()
        page.goto(f"{self.base_url}/auth/login", wait_until="domcontentloaded")
        self._require_login_form(page)
        token = page.locator('form#login-form [name="csrf_token"]').input_value()
        status = page.evaluate(
            """async ({token, role}) => {
                const response = await fetch("/auth/select-role", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/x-www-form-urlencoded",
                        "Accept": "application/json",
                    },
                    body: new URLSearchParams({csrf_token: token, role}),
                });
                return response.status;
            }""",
            {"token": token, "role": role},
        )
        _require(status == 200, f"{role} 身份选择失败")

        if student:
            page.goto(f"{self.base_url}/auth/student-context", wait_until="domcontentloaded")
            selected = page.evaluate(
                """schoolName => {
                    const university = document.querySelector("#university_id");
                    const campus = document.querySelector("#campus_id");
                    const option = [...university.options].find(
                        item => item.textContent.includes(schoolName)
                    );
                    if (!option) return false;
                    university.value = option.value;
                    const campusOption = [...campus.options].find(
                        item => item.dataset.university === option.value
                    );
                    if (!campusOption) return false;
                    campusOption.hidden = false;
                    campusOption.disabled = false;
                    campus.value = campusOption.value;
                    document.querySelector("#student-context-form").requestSubmit();
                    return true;
                }""",
                self.school_name,
            )
            _require(selected, "没有找到公网验收学校或校区")
            page.wait_for_url("**/auth/login", timeout=30_000)

        page.goto(f"{self.base_url}/auth/login", wait_until="domcontentloaded")
        self._wait_for_turnstile(page)
        page.locator("#identifier").fill(account["login"])
        page.locator("#password").fill(account["password"])
        page.locator("#login-form").evaluate("form => form.requestSubmit()")
        page.wait_for_url(
            lambda url: "/auth/login" not in url,
            timeout=60_000,
        )
        _require("/me/password" not in page.url, f"{role} 账号仍要求修改初始密码")
        page.wait_for_load_state("domcontentloaded")
        return page

    @staticmethod
    def _wait_for_turnstile(page: Page) -> None:
        for attempt in range(3):
            try:
                page.wait_for_function(
                    """() => {
                        const field = document.querySelector(
                            '[name="cf-turnstile-response"]'
                        );
                        return Boolean(field && field.value && field.value.length > 10);
                    }""",
                    timeout=60_000,
                )
                return
            except Exception:
                if attempt == 2:
                    raise
                page.reload(wait_until="domcontentloaded")
                page.wait_for_timeout(8_000)

    @staticmethod
    def _require_login_form(page: Page) -> None:
        if page.locator("form#login-form").count():
            return
        body = page.locator("body").inner_text()[:300].replace("\n", " ")
        raise RuntimeError(f"公网登录页未加载：{page.url} | {page.title()} | {body}")

    def registration_form_is_public(self) -> None:
        _, page = self.context()
        page.goto(f"{self.base_url}/auth/login", wait_until="domcontentloaded")
        self._require_login_form(page)
        token = page.locator('form#login-form [name="csrf_token"]').input_value()
        status = page.evaluate(
            """async token => {
                const response = await fetch("/auth/select-role", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/x-www-form-urlencoded",
                        "Accept": "application/json",
                    },
                    body: new URLSearchParams({csrf_token: token, role: "student"}),
                });
                return response.status;
            }""",
            token,
        )
        _require(status == 200, f"公开注册入口无法选择学生身份：HTTP {status}")
        page.goto(f"{self.base_url}/auth/student-context", wait_until="domcontentloaded")
        if not page.locator("#university_id").count():
            body = page.locator("body").inner_text()[:300].replace("\n", " ")
            raise RuntimeError(
                f"公网学校上下文未加载：{page.url} | {page.title()} | {body}"
            )
        body = page.locator("body").inner_text()
        _require(
            " · 本科）" not in body and " · 专科）" not in body,
            "学校选择仍显示本专科分类标签",
        )
        selected = page.evaluate(
            """schoolName => {
                const university = document.querySelector("#university_id");
                const campus = document.querySelector("#campus_id");
                const option = [...university.options].find(
                    item => item.textContent.includes(schoolName)
                );
                if (!option) return false;
                university.value = option.value;
                const campusOption = [...campus.options].find(
                    item => item.dataset.university === option.value
                );
                if (!campusOption) return false;
                campusOption.hidden = false;
                campusOption.disabled = false;
                campus.value = campusOption.value;
                document.querySelector("#student-context-form").requestSubmit();
                return true;
            }""",
            self.school_name,
        )
        _require(selected, "注册流程无法选择验收学校")
        page.wait_for_url("**/auth/login", timeout=30_000)
        page.goto(f"{self.base_url}/auth/register", wait_until="domcontentloaded")
        _require(page.locator("#student_no").is_visible(), "公网注册表单未开放")
        _require(page.locator("#phone").is_visible(), "公网注册手机号字段缺失")
        _require("安全验证" in page.locator("body").inner_text(), "公网注册安全验证缺失")
        print("[PASS] 公网学生选择、学校上下文和注册入口")

    def create_item(self, page: Page, mode: str, label: str) -> int:
        page.goto(f"{self.base_url}/items/new", wait_until="domcontentloaded")
        page.locator("#title").fill(f"自动验收 {self.run_id} {label}")
        page.locator("#description").fill("公网多角色自动验收物资，不含个人信息。")
        page.locator("#category_id").select_option(index=1)
        page.locator("#mode").select_option(mode)
        page.locator("#condition").select_option("good")
        page.locator("#campus_id").select_option(index=1)
        if mode == "sale":
            page.locator("#sale_price").fill("88.00")
        page.get_by_role("button", name="发布物品", exact=True).click()
        page.wait_for_url(re.compile(r"/items/\d+$"))
        item_id = int(page.url.rstrip("/").rsplit("/", 1)[-1])
        print(f"[PASS] 学生发布 {mode} 物品 #{item_id}")
        return item_id

    def request_item(self, page: Page, item_id: int, mode: str) -> int:
        page.goto(f"{self.base_url}/items/{item_id}", wait_until="domcontentloaded")
        if mode == "borrow":
            start = (datetime.now(UTC) + timedelta(days=1)).date().isoformat()
            due = (datetime.now(UTC) + timedelta(days=4)).date().isoformat()
            page.locator("#start_date").fill(start)
            page.locator("#due_date").fill(due)
            page.locator("#request_note").fill("公网借用闭环验收")
            page.get_by_role("button", name="提交借用申请", exact=True).click()
        elif mode == "sale":
            page.locator("#purchase_note").fill("公网模拟支付闭环验收")
            page.get_by_role("button", name="提交购买申请", exact=True).click()
        elif mode == "give":
            page.locator("#give_note").fill("公网赠送闭环验收")
            page.get_by_role("button", name="提交领取申请", exact=True).click()
        else:
            page.locator("#station_id").select_option(index=0)
            start = datetime.now(UTC) + timedelta(days=1)
            page.locator("#preferred_start").fill(start.strftime("%Y-%m-%dT%H:%M"))
            page.locator("#preferred_end").fill(
                (start + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")
            )
            page.locator("#request_note").fill("公网回收闭环验收")
            page.get_by_role("button", name="提交回收申请", exact=True).click()
        page.wait_for_url(re.compile(r"/requests/\d+$"))
        request_id = int(page.url.rstrip("/").rsplit("/", 1)[-1])
        print(f"[PASS] {mode} 申请已提交 #{request_id}")
        return request_id

    def open_request(self, page: Page, request_id: int) -> None:
        page.goto(f"{self.base_url}/requests/{request_id}", wait_until="domcontentloaded")

    def click(self, page: Page, label: str) -> None:
        page.get_by_role("button", name=label, exact=True).click()
        page.wait_for_load_state("domcontentloaded")

    def issue_code(self, page: Page, request_id: int) -> str:
        self.open_request(page, request_id)
        page.get_by_role("button", name="生成交接码", exact=True).click()
        page.wait_for_load_state("domcontentloaded")
        body = page.locator("body").inner_text()
        match = re.search(r"交接码已生成（10 分钟内有效）：(\d{6})", body)
        _require(bool(match), "生成交接码后没有看到 6 位交接码")
        return str(match.group(1))

    def confirm_handover(self, page: Page, request_id: int, code: str) -> None:
        self.open_request(page, request_id)
        page.locator("#code").fill(code)
        self.click(page, "确认取件")

    def sale_loop(
        self,
        seller: Page,
        buyer: Page,
    ) -> None:
        item_id = self.create_item(seller, "sale", "模拟支付教材")
        request_id = self.request_item(buyer, item_id, "sale")
        self.open_request(seller, request_id)
        self.click(seller, "接受申请")

        seller.goto(
            f"{self.base_url}/messages/requests/{request_id}",
            wait_until="domcontentloaded",
        )
        seller.locator("#body").fill("公网模拟支付交接安排验收。")
        self.click(seller, "发送")
        buyer.goto(f"{self.base_url}/messages/requests/{request_id}", wait_until="domcontentloaded")
        _require(
            "公网模拟支付交接安排验收。" in buyer.locator("body").inner_text(),
            "已接受流转双方无法看到公网私聊",
        )

        self.open_request(buyer, request_id)
        self.click(buyer, "模拟支付成功")
        _require("待交接" in buyer.locator("body").inner_text(), "模拟支付后未进入待交接")
        code = self.issue_code(seller, request_id)
        self.confirm_handover(buyer, request_id, code)
        _require("已完成" in buyer.locator("body").inner_text(), "模拟支付闭环未完成")
        print(f"[PASS] 出售—模拟支付—私聊—交接闭环 #{request_id}")

    def borrow_loop(self, owner: Page, borrower: Page) -> None:
        item_id = self.create_item(owner, "borrow", "借用教材")
        request_id = self.request_item(borrower, item_id, "borrow")
        self.open_request(owner, request_id)
        self.click(owner, "接受申请")
        code = self.issue_code(owner, request_id)
        self.confirm_handover(borrower, request_id, code)
        _require("借用中" in borrower.locator("body").inner_text(), "借用交接后未进入借用中")
        self.open_request(borrower, request_id)
        borrower.locator("#return_note").fill("公网归还闭环验收")
        self.click(borrower, "提交归还")
        self.open_request(owner, request_id)
        self.click(owner, "确认归还完成")
        _require("已完成" in owner.locator("body").inner_text(), "借用归还闭环未完成")
        print(f"[PASS] 借用—取件—归还闭环 #{request_id}")

    def giveaway_loop(self, owner: Page, taker: Page) -> None:
        item_id = self.create_item(owner, "give", "赠送台历")
        request_id = self.request_item(taker, item_id, "give")
        self.open_request(owner, request_id)
        self.click(owner, "接受申请")
        code = self.issue_code(owner, request_id)
        self.confirm_handover(taker, request_id, code)
        _require("已完成" in taker.locator("body").inner_text(), "赠送交接闭环未完成")
        print(f"[PASS] 赠送—领取—交接闭环 #{request_id}")

    def recycle_loop(self, owner: Page, manager: Page) -> None:
        item_id = self.create_item(owner, "recycle", "回收衣物")
        request_id = self.request_item(owner, item_id, "recycle")
        self.open_request(manager, request_id)
        self.click(manager, "接受申请")
        code = self.issue_code(owner, request_id)
        self.confirm_handover(manager, request_id, code)
        _require("待回收验收" in manager.locator("body").inner_text(), "回收送达后未待验收")
        self.click(manager, "验收通过")
        _require("已完成" in manager.locator("body").inner_text(), "回收验收闭环未完成")
        print(f"[PASS] 回收—站点接收—验收闭环 #{request_id}")

    def charity_loop(self, manager: Page, donor: Page) -> None:
        project_title = f"自动验收公益项目 {self.run_id}"
        manager.goto(f"{self.base_url}/charity/projects/new", wait_until="domcontentloaded")
        manager.locator("#title").fill(project_title)
        manager.locator("#description").fill("公网公益实物捐赠与核验闭环验收。")
        manager.locator("#recipient_org").fill("课程演示公益接收点")
        manager.locator("#public_summary").fill("仅验收实物流程，不接受资金。")
        manager.locator("#deadline").fill("2030-12-31T18:00")
        manager.locator("#need_name_0").fill("验收文具")
        manager.locator("#need_category_0").select_option(index=0)
        manager.locator("#need_target_0").fill("1")
        manager.locator("#need_unit_0").fill("套")
        manager.get_by_role("button", name="创建项目", exact=True).click()
        manager.wait_for_url(re.compile(r"/charity/\d+$"))
        project_id = int(manager.url.rstrip("/").rsplit("/", 1)[-1])

        donor.goto(f"{self.base_url}/charity/{project_id}/donate", wait_until="domcontentloaded")
        donor.locator("#station_id").select_option(index=0)
        quantity = donor.locator('input[name^="quantity_"]').first
        quantity.fill("1")
        donor.locator("#donor_note").fill("公网公益捐赠闭环验收")
        donor.get_by_role("button", name="提交捐赠", exact=True).click()
        donor.wait_for_url(f"{self.base_url}/charity/{project_id}")
        _require("等待站点核验" in donor.locator("body").inner_text(), "公益捐赠未进入待核验")

        manager.goto(f"{self.base_url}/station/donations", wait_until="domcontentloaded")
        card = manager.locator(".item-card").filter(has_text=project_title).first
        _require(card.count() == 1, "站点工作台未显示待核验公益捐赠")
        card.get_by_role("button", name="接收", exact=True).click()
        manager.wait_for_load_state("domcontentloaded")
        _require("进度已更新" in manager.locator("body").inner_text(), "公益核验未更新进度")

        manager.goto(
            f"{self.base_url}/station/receipts/new?project_id={project_id}",
            wait_until="domcontentloaded",
        )
        manager.locator('select[name="station_id"]').select_option(index=0)
        manager.locator('input[name="title"]').fill(f"自动验收回执 {self.run_id}")
        manager.locator('input[name="recipient_org"]').fill("课程演示公益接收点")
        received_at = datetime.now(UTC) - timedelta(minutes=1)
        manager.locator('input[name="received_at"]').fill(received_at.strftime("%Y-%m-%dT%H:%M"))
        manager.locator('textarea[name="public_note"]').fill("公网验收回执，不含个人信息。")
        manager.get_by_role("button", name="公示回执", exact=True).click()
        manager.wait_for_url(re.compile(r"/charity/receipts/\d+$"))
        _require("公网验收回执" in manager.locator("body").inner_text(), "公益回执未生成")
        print(f"[PASS] 公益项目—实物捐赠—核验—回执闭环 #{project_id}")

    def role_boundaries(
        self,
        platform_admin: Page,
        school_admin: Page,
        station_manager: Page,
        student: Page,
    ) -> None:
        platform_admin.goto(f"{self.base_url}/admin/operations", wait_until="domcontentloaded")
        _require(
            "运维" in platform_admin.locator("body").inner_text(),
            "平台管理员无法进入运维中心",
        )
        school_admin.goto(f"{self.base_url}/admin/", wait_until="domcontentloaded")
        _require("管理" in school_admin.locator("body").inner_text(), "校级管理员无法进入管理页")
        school_admin.goto(f"{self.base_url}/admin/operations", wait_until="domcontentloaded")
        _require("运维安全" not in school_admin.locator("body").inner_text(), "校级管理员越权运维")
        station_manager.goto(f"{self.base_url}/station", wait_until="domcontentloaded")
        _require("站点工作台" in station_manager.locator("body").inner_text(), "站点工作台不可用")
        student.goto(f"{self.base_url}/station", wait_until="domcontentloaded")
        _require("站点工作台" not in student.locator("body").inner_text(), "学生越权进入站点")
        print("[PASS] 平台—学校—站点—学生权限边界")

    def close(self) -> None:
        for context in reversed(self.contexts):
            context.close()


def main() -> int:
    raw = os.environ.get("QINGHE_PUBLIC_E2E_CONFIG")
    if not raw:
        print("缺少 QINGHE_PUBLIC_E2E_CONFIG，未执行公网验收。", file=sys.stderr)
        return 2
    config = json.loads(raw)
    headless = os.environ.get("QINGHE_E2E_HEADLESS", "1") not in {"0", "false", "False"}

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=headless)
        smoke = PublicE2E(config, browser=browser, headless=headless)
        try:
            smoke.registration_form_is_public()
            platform_admin = smoke.login(
                config["platform_admin"], role="platform_admin", student=False
            )
            school_admin = smoke.login(
                config["school_admin"], role="university_admin", student=False
            )
            station_manager = smoke.login(
                config["station_manager"], role="station_manager", student=False
            )
            student_a = smoke.login(config["students"][0], role="student", student=True)
            student_b = smoke.login(config["students"][1], role="student", student=True)

            smoke.role_boundaries(
                platform_admin, school_admin, station_manager, student_a
            )
            smoke.sale_loop(student_a, student_b)
            smoke.borrow_loop(student_a, student_b)
            smoke.giveaway_loop(student_a, student_b)
            smoke.recycle_loop(student_a, station_manager)
            smoke.charity_loop(station_manager, student_a)
        finally:
            smoke.close()
            browser.close()
    print("PUBLIC_E2E_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
