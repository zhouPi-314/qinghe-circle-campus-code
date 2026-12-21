# ruff: noqa
"""Public E2E orchestration executed through the pinned Mode A wrapper.

This file is intentionally piped into Invoke-BrowserUse.ps1. It reads account
credentials from QINGHE_PUBLIC_E2E_CONFIG and never prints or persists them.
"""

import json
import os
import re
import urllib.request
from datetime import UTC, datetime, timedelta

BASE = "https://qinghecircle.dpdns.org"
CONFIG = json.loads(os.environ["QINGHE_PUBLIC_E2E_CONFIG"])
SCHOOL = CONFIG["school_name"]
RUN_ID = datetime.now(UTC).strftime("%m%d%H%M%S")


def pass_(message):
    print("[PASS]", message, flush=True)


def wait_for_health():
    for _ in range(8):
        try:
            with urllib.request.urlopen(BASE + "/health", timeout=15) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if payload.get("status") == "ok":
                return
        except Exception:
            pass
        wait(4)
    raise RuntimeError("公网应用或数据库健康检查未恢复")


def logout():
    goto_url(BASE + "/")
    wait_for_load()
    token = js(
        """document.querySelector(
            '[action="/auth/logout"] [name="csrf_token"]'
        )?.value || ''"""
    )
    if token:
        js(
            f"""(async()=>{{
                await fetch('/auth/logout', {{
                    method:'POST',
                    headers:{{'Content-Type':'application/x-www-form-urlencoded'}},
                    body:new URLSearchParams({{csrf_token:{json.dumps(token)}}})
                }});
                return true;
            }})()"""
        )
        wait(2)


def choose_role(role):
    goto_url(BASE + "/auth/login")
    wait_for_load()
    token = js(
        """document.querySelector('#login-form [name="csrf_token"]')?.value || ''"""
    )
    if not token:
        raise RuntimeError("公网登录表单未加载")
    status = js(
        f"""(async()=>{{
            const response = await fetch('/auth/select-role', {{
                method:'POST',
                headers:{{
                    'Content-Type':'application/x-www-form-urlencoded',
                    'Accept':'application/json'
                }},
                body:new URLSearchParams({{
                    csrf_token:{json.dumps(token)},
                    role:{json.dumps(role)}
                }})
            }});
            return response.status;
        }})()"""
    )
    if status != 200:
        raise RuntimeError(f"公网身份选择失败：HTTP {status}")
    wait(2)


def wait_turnstile():
    for attempt in range(2):
        for _ in range(30):
            token = js(
                """document.querySelector(
                    '[name="cf-turnstile-response"]'
                )?.value || ''"""
            )
            if token:
                return
            wait(2)
        if attempt == 0:
            goto_url(BASE + "/auth/login")
            wait_for_load()
            wait(10)
    raise RuntimeError("公网 Cloudflare Turnstile 未返回有效令牌")


def submit_login(account):
    wait_turnstile()
    js(
        f"""(()=>{{
            const set=(selector,value)=>{{
                const element=document.querySelector(selector);
                element.value=value;
                element.dispatchEvent(new Event('input',{{bubbles:true}}));
                element.dispatchEvent(new Event('change',{{bubbles:true}}));
            }};
            set('#identifier',{json.dumps(account["login"], ensure_ascii=False)});
            set('#password',{json.dumps(account["password"])});
            document.querySelector('#login-form').requestSubmit();
            return true;
        }})()"""
    )
    wait(7)
    info = page_info()
    if "/auth/login" in info["url"]:
        alerts = js(
            """JSON.stringify([...document.querySelectorAll(
                '.login-alert,.field-error,.flash'
            )].map(x=>x.innerText.trim()).filter(Boolean))"""
        )
        raise RuntimeError("公网账号登录失败，页面提示：" + alerts)
    if "/me/password" in info["url"]:
        raise RuntimeError("公网验收账号要求修改初始密码")


def login_manager(account, role):
    logout()
    choose_role(role)
    goto_url(BASE + "/auth/login")
    wait_for_load()
    submit_login(account)


def login_student(account):
    logout()
    choose_role("student")
    goto_url(BASE + "/auth/student-context")
    wait_for_load()
    selected = js(
        f"""(()=>{{
            const university=document.querySelector('#university_id');
            const campus=document.querySelector('#campus_id');
            const option=[...university.options].find(
                item=>item.textContent.includes({json.dumps(SCHOOL, ensure_ascii=False)})
            );
            if(!option) return false;
            university.value=option.value;
            university.dispatchEvent(new Event('change',{{bubbles:true}}));
            const campusOption=[...campus.options].find(
                item=>item.dataset.university===option.value
            );
            if(!campusOption) return false;
            campusOption.hidden=false;
            campusOption.disabled=false;
            campus.value=campusOption.value;
            campus.dispatchEvent(new Event('change',{{bubbles:true}}));
            document.querySelector('#student-context-form').requestSubmit();
            return true;
        }})()"""
    )
    if not selected:
        raise RuntimeError("公网学校上下文不存在")
    wait(4)
    goto_url(BASE + "/auth/login")
    wait_for_load()
    submit_login(account)


def submit_action(path, action_suffix, label):
    goto_url(BASE + path)
    wait_for_load()
    clicked = js(
        f"""(()=>{{
            const form=document.querySelector(
                'form[action$={json.dumps(action_suffix)}]'
            );
            if(!form) return false;
            const button=[...form.querySelectorAll('button')].find(
                item=>item.textContent.trim()==={json.dumps(label, ensure_ascii=False)}
            );
            if(button) form.requestSubmit(button);
            else form.requestSubmit();
            return true;
        }})()"""
    )
    if not clicked:
        raise RuntimeError(f"未找到公网操作：{label}")
    wait(4)


def create_item(mode, label):
    goto_url(BASE + "/items/new")
    wait_for_load()
    js(
        f"""(()=>{{
            const form=document.querySelector('form[action="/items/new"]');
            const set=(selector,value)=>{{
                const element=document.querySelector(selector);
                element.value=value;
                element.dispatchEvent(new Event('input',{{bubbles:true}}));
                element.dispatchEvent(new Event('change',{{bubbles:true}}));
            }};
            set('#title',{json.dumps("公网验收 " + RUN_ID + " " + label, ensure_ascii=False)});
            set('#description','公网真实业务验收，不含个人信息。');
            set('#category_id',document.querySelector('#category_id').options[1].value);
            set('#mode',{json.dumps(mode)});
            set('#condition','good');
            set('#campus_id',document.querySelector('#campus_id').options[1].value);
            if({json.dumps(mode)}==='sale') set('#sale_price','88.00');
            form.requestSubmit();
            return true;
        }})()"""
    )
    wait(5)
    match = re.search(r"/items/(\d+)", page_info()["url"])
    if not match:
        raise RuntimeError(f"公网发布 {mode} 物品后未进入详情页")
    item_id = int(match.group(1))
    pass_(f"发布 {mode} 物品 #{item_id}")
    return item_id


def request_item(item_id, mode):
    goto_url(f"{BASE}/items/{item_id}")
    wait_for_load()
    if mode == "borrow":
        start = (datetime.now(UTC) + timedelta(days=1)).date().isoformat()
        due = (datetime.now(UTC) + timedelta(days=4)).date().isoformat()
        js(
            f"""(()=>{{
                document.querySelector('#start_date').value={json.dumps(start)};
                document.querySelector('#due_date').value={json.dumps(due)};
                document.querySelector('#request_note').value='公网借用闭环验收';
                document.querySelector('form[action$="/borrow"]').requestSubmit();
                return true;
            }})()"""
        )
    elif mode == "sale":
        js(
            """(()=>{
                document.querySelector('#purchase_note').value='公网模拟支付闭环验收';
                document.querySelector('form[action$="/purchase"]').requestSubmit();
                return true;
            })()"""
        )
    elif mode == "give":
        js(
            """(()=>{
                document.querySelector('#give_note').value='公网赠送闭环验收';
                document.querySelector('form[action$="/giveaway"]').requestSubmit();
                return true;
            })()"""
        )
    else:
        start = datetime.now(UTC) + timedelta(days=1)
        js(
            f"""(()=>{{
                document.querySelector('#station_id').options[0].selected=true;
                document.querySelector('#preferred_start').value=
                    {json.dumps(start.strftime("%Y-%m-%dT%H:%M"))};
                document.querySelector('#preferred_end').value=
                    {json.dumps((start + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M"))};
                document.querySelector('#request_note').value='公网回收闭环验收';
                document.querySelector('form[action$="/recycle"]').requestSubmit();
                return true;
            }})()"""
        )
    wait(5)
    match = re.search(r"/requests/(\d+)", page_info()["url"])
    if not match:
        raise RuntimeError(f"公网 {mode} 申请未创建")
    request_id = int(match.group(1))
    pass_(f"提交 {mode} 申请 #{request_id}")
    return request_id


def accept_request(request_id):
    submit_action(f"/requests/{request_id}", "/decide", "接受申请")


def issue_code(request_id):
    submit_action(f"/requests/{request_id}", "/issue-code", "生成交接码")
    body = js("document.body.innerText")
    match = re.search(r"交接码已生成（10 分钟内有效）：(\d{6})", body)
    if not match:
        raise RuntimeError(f"申请 #{request_id} 未生成 6 位交接码")
    return match.group(1)


def confirm_request(request_id, code):
    goto_url(f"{BASE}/requests/{request_id}")
    wait_for_load()
    js(
        f"""(()=>{{
            document.querySelector('#code').value={json.dumps(code)};
            document.querySelector('form[action$="/confirm-handover"]').requestSubmit();
            return true;
        }})()"""
    )
    wait(4)


def registration_entry():
    logout()
    choose_role("student")
    goto_url(BASE + "/auth/student-context")
    wait_for_load()
    body = js("document.body.innerText")
    if " · 本科）" in body or " · 专科）" in body:
        raise RuntimeError("公网学校选择仍显示本专科分类标签")
    selected = js(
        f"""(()=>{{
            const u=document.querySelector('#university_id');
            const c=document.querySelector('#campus_id');
            const option=[...u.options].find(
                item=>item.textContent.includes({json.dumps(SCHOOL, ensure_ascii=False)})
            );
            if(!option) return false;
            u.value=option.value;
            const campus=[...c.options].find(
                item=>item.dataset.university===option.value
            );
            if(!campus) return false;
            campus.hidden=false;
            campus.disabled=false;
            c.value=campus.value;
            document.querySelector('#student-context-form').requestSubmit();
            return true;
        }})()"""
    )
    if not selected:
        raise RuntimeError("公网注册无法选择验收学校")
    wait(4)
    goto_url(BASE + "/auth/register")
    wait_for_load()
    body = js("document.body.innerText")
    if "学生注册" not in body or "图形验证码" not in body or "短信验证码" not in body:
        raise RuntimeError("公网注册入口、图形验证码或短信验证码未开放")
    pass_("学校选择、注册入口、图形验证码与短信验证码")


def manager_boundaries():
    admin = CONFIG["platform_admin"]
    login_manager(admin, "platform_admin")
    goto_url(BASE + "/admin/operations")
    wait_for_load()
    if "运维" not in js("document.body.innerText"):
        raise RuntimeError("平台管理员无法进入运维中心")

    school = CONFIG["school_admin"]
    login_manager(school, "university_admin")
    goto_url(BASE + "/admin/")
    wait_for_load()
    if "管理" not in js("document.body.innerText"):
        raise RuntimeError("校级管理员无法进入管理页")
    goto_url(BASE + "/admin/operations")
    wait_for_load()
    if "运维安全" in js("document.body.innerText"):
        raise RuntimeError("校级管理员越权进入运维中心")
    pass_("平台管理员与校级管理员权限边界")


def create_charity_project(manager):
    title = "公网自动验收公益项目 " + RUN_ID
    login_manager(manager, "station_manager")
    goto_url(BASE + "/charity/projects/new")
    wait_for_load()
    js(
        f"""(()=>{{
            const set=(selector,value)=>{{
                const element=document.querySelector(selector);
                element.value=value;
                element.dispatchEvent(new Event('input',{{bubbles:true}}));
                element.dispatchEvent(new Event('change',{{bubbles:true}}));
            }};
            set('#title',{json.dumps(title, ensure_ascii=False)});
            set('#description','公网公益实物捐赠与核验闭环验收。');
            set('#recipient_org','课程演示公益接收点');
            set('#public_summary','仅验收实物流程，不接受资金。');
            set('#deadline','2030-12-31T18:00');
            set('#need_name_0','验收文具');
            set('#need_category_0',document.querySelector('#need_category_0').options[0].value);
            set('#need_target_0','1');
            set('#need_unit_0','套');
            document.querySelector('form[method="post"]').requestSubmit();
            return true;
        }})()"""
    )
    wait(5)
    match = re.search(r"/charity/(\d+)$", page_info()["url"])
    if not match:
        raise RuntimeError("公网公益项目未创建")
    project_id = int(match.group(1))
    pass_(f"公益项目 #{project_id}")
    return project_id, title


def donate_to_project(project_id):
    goto_url(f"{BASE}/charity/{project_id}/donate")
    wait_for_load()
    js(
        """(()=>{
            const station=document.querySelector('#station_id');
            station.options[0].selected=true;
            const quantity=document.querySelector('input[name^="quantity_"]');
            quantity.value='1';
            document.querySelector('#donor_note').value='公网公益捐赠闭环验收';
            document.querySelector('form[method="post"]').requestSubmit();
            return true;
        })()"""
    )
    wait(5)
    if "等待站点核验" not in js("document.body.innerText"):
        raise RuntimeError("公网公益捐赠未进入待核验")
    pass_(f"公益捐赠 #{project_id}")


def review_donation_and_publish(project_id, title):
    goto_url(BASE + "/station/donations")
    wait_for_load()
    accepted = js(
        f"""(()=>{{
            const card=[...document.querySelectorAll('.item-card')].find(
                item=>item.innerText.includes({json.dumps(title, ensure_ascii=False)})
            );
            if(!card) return false;
            const button=[...card.querySelectorAll('button')].find(
                item=>item.textContent.trim()==='接收'
            );
            if(!button) return false;
            button.form.requestSubmit(button);
            return true;
        }})()"""
    )
    if not accepted:
        raise RuntimeError("站点工作台未显示公网待核验捐赠")
    wait(5)

    goto_url(f"{BASE}/station/receipts/new?project_id={project_id}")
    wait_for_load()
    received_at = (datetime.now(UTC) - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M")
    js(
        f"""(()=>{{
            document.querySelector('select[name="station_id"]').options[0].selected=true;
            document.querySelector('input[name="title"]').value=
                {json.dumps("公网验收回执 " + RUN_ID, ensure_ascii=False)};
            document.querySelector('input[name="recipient_org"]').value='课程演示公益接收点';
            document.querySelector('input[name="received_at"]').value={json.dumps(received_at)};
            document.querySelector('textarea[name="public_note"]').value=
                '公网验收回执，不含个人信息。';
            document.querySelector('form[method="post"]').requestSubmit();
            return true;
        }})()"""
    )
    wait(5)
    if not re.search(r"/charity/receipts/\d+$", page_info()["url"]):
        raise RuntimeError("公网公益回执未生成")
    pass_("公益项目、捐赠核验与脱敏回执")


def run():
    wait_for_health()
    students = CONFIG["students"]
    manager = CONFIG["station_manager"]
    registration_entry()
    manager_boundaries()
    project_id, project_title = create_charity_project(manager)

    login_student(students[0])
    sale_item = create_item("sale", "模拟支付教材")
    borrow_item = create_item("borrow", "借用教材")
    give_item = create_item("give", "赠送台历")
    recycle_item = create_item("recycle", "回收衣物")
    recycle_request = request_item(recycle_item, "recycle")
    donate_to_project(project_id)

    login_student(students[1])
    sale_request = request_item(sale_item, "sale")
    borrow_request = request_item(borrow_item, "borrow")
    give_request = request_item(give_item, "give")

    login_student(students[0])
    accept_request(sale_request)
    accept_request(borrow_request)
    accept_request(give_request)
    goto_url(f"{BASE}/messages/requests/{sale_request}")
    wait_for_load()
    js(
        """(()=>{
            document.querySelector('#body').value='公网模拟支付交接安排验收。';
            document.querySelector('form[action$="/send"]').requestSubmit();
            return true;
        })()"""
    )
    wait(4)
    borrow_code = issue_code(borrow_request)
    give_code = issue_code(give_request)

    login_student(students[1])
    goto_url(f"{BASE}/messages/requests/{sale_request}")
    wait_for_load()
    if "公网模拟支付交接安排验收。" not in js("document.body.innerText"):
        raise RuntimeError("公网私聊消息对接收方不可见")
    submit_action(
        f"/requests/{sale_request}", "/pay", "模拟支付成功"
    )
    if "待交接" not in js("document.body.innerText"):
        raise RuntimeError("模拟支付成功后未进入待交接")
    confirm_request(borrow_request, borrow_code)
    if "借用中" not in js("document.body.innerText"):
        raise RuntimeError("借用交接后未进入借用中")
    goto_url(f"{BASE}/requests/{borrow_request}")
    wait_for_load()
    js(
        """(()=>{
            document.querySelector('#return_note').value='公网归还闭环验收';
            document.querySelector('form[action$="/return"]').requestSubmit();
            return true;
        })()"""
    )
    wait(4)
    confirm_request(give_request, give_code)
    if "已完成" not in js("document.body.innerText"):
        raise RuntimeError("赠送交接未完成")
    pass_("出售模拟支付、定向私聊、借用归还、免费赠送")

    login_manager(manager, "station_manager")
    accept_request(recycle_request)
    review_donation_and_publish(project_id, project_title)

    login_student(students[0])
    goto_url(f"{BASE}/requests/{borrow_request}")
    wait_for_load()
    js(
        """(()=>{
            const button=[...document.querySelectorAll('button')].find(
                item=>item.textContent.trim()==='确认归还完成'
            );
            if(!button) return false;
            button.form.requestSubmit(button);
            return true;
        })()"""
    )
    wait(4)
    if "已完成" not in js("document.body.innerText"):
        raise RuntimeError("出借人确认归还后未完成")
    sale_code = issue_code(sale_request)
    recycle_code = issue_code(recycle_request)

    login_student(students[1])
    confirm_request(sale_request, sale_code)
    if "已完成" not in js("document.body.innerText"):
        raise RuntimeError("出售模拟支付闭环未完成")

    login_manager(manager, "station_manager")
    confirm_request(recycle_request, recycle_code)
    if "待回收验收" not in js("document.body.innerText"):
        raise RuntimeError("回收送达后未等待验收")
    submit_action(
        f"/requests/{recycle_request}", "/inspect", "验收通过"
    )
    if "已完成" not in js("document.body.innerText"):
        raise RuntimeError("回收验收闭环未完成")

    login_student(students[0])
    goto_url(BASE + "/station")
    wait_for_load()
    if "站点工作台" in js("document.body.innerText"):
        raise RuntimeError("学生越权进入站点工作台")
    pass_("回收验收与学生权限边界")
    print("PUBLIC_BROWSER_E2E_OK", flush=True)


run()
