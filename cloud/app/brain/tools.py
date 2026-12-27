"""The brain's tool table: one JSON schema per tool, enums generated from kinds.KINDS.

Adding a kind or a list is a row in `blocks/kinds.py`; the enums below follow.
"""

from __future__ import annotations

import functools
import logging
import time
from typing import Any, Callable, Dict, List

from app.blocks.kinds import KINDS, LIST, LOG, SCHEDULE, names
from app.brain.model import CUT_ARGS
from app.brain import tools_blocks as B
from app.brain import tools_boards as BD
from app.brain import tools_brief as BR
from app.brain import tools_browser as BW
from app.brain import tools_connections as CN
from app.brain import tools_devices as DV
from app.brain import tools_face as FC
from app.brain import tools_focus as FO
from app.brain import tools_idle as ID
from app.brain import tools_ir as IR
from app.brain import tools_notify as NO
from app.brain import tools_recall as RE
from app.brain import tools_files as FI
from app.brain import tools_receipts as RC
from app.brain import tools_robot_events as RV
from app.brain import tools_robot_update as RU
from app.brain import tools_self as SF
from app.brain import tools_settings as ST
from app.brain import tools_skills as SK
from app.brain import tools_jobs as J
from app.brain import tools_layout as LY
from app.brain import tools_learning as L
from app.brain import tools_listen as LI
from app.brain import tools_people as PE
from app.brain import tools_photos as PH
from app.brain import tools_radio as RA
from app.brain import tools_schedules as SC
from app.brain import tools_tables as TB
from app.brain import tools_tasks as T
from app.brain import tools_world as X
from app.brain import tool_args
from app.brain.ctx import IN_TOOL, TurnCtx, refused
from app.brain.when import PERIODS
from app.features import trace_store
from app.utils import turn_timing

logger = logging.getLogger(__name__)

_S = {"type": "string"}
_I = {"type": "integer"}


def _obj(props: Dict[str, Any], required: List[str]) -> Dict[str, Any]:
    return {"type": "object", "properties": props, "required": required}


# Kinds the model never writes through the block tools: a task has its own tool and a yes, the
# weekly summary its own setting.
_NOT_BY_BLOCK_TOOLS = ("task", "weekly_summary")


def _enum(block: str, desc: str) -> Dict[str, Any]:
    plain = [n for n in names(block) if not n.endswith(":") and n not in _NOT_BY_BLOCK_TOOLS]
    labels = "، ".join(f"{k.name}={k.ar}" for k in KINDS if k.block == block
                      and not k.name.endswith(":") and k.name not in _NOT_BY_BLOCK_TOOLS)
    return {"type": "string", "enum": plain, "description": f"{desc} ({labels})"}


def _list_enum(labels: bool = False) -> Dict[str, Any]:
    """The lists by name; their Arabic labels once, on `list_add` (``labels``): repeated on
    every list field they cost the prompt hundreds of tokens and taught nothing more."""
    spec = _enum(LIST, "القائمة") if labels else {"type": "string", "enum": [
        n for n in names(LIST) if not n.endswith(":")]}
    if any(n.endswith(":") for n in names(LIST)):
        spec["enum"] = spec["enum"] + ["project"]
        spec["description"] = spec.get("description", "القائمة") + "؛ project مع حقل project لقائمة مشروع"
    return spec


# The extra fields, named: the voice model drops a free-form object, so an amount, a
# mood, a habit's days or a task's repeat would never reach the tool.
_N = {"type": "number"}
LOG_DATA = {"type": "object", "description": "حقول إضافية حسب النوع (اختياري)", "properties": {
    "amount": {**_N, "description": "مبلغ المصروف زي ما حكاه، بلا تحويل"},
    "currency": {**_S, "description": "عملة المصروف ISO بس لو حكاها (شيكل ILS، جنيه EGP، دينار JOD، دولار USD...)؛ ما تخمّنيها ولا تحوّلي"},
    "category": {**_S, "description": "تصنيف المصروف: food transport shopping bills fun health other"},
    "mood": {**_S, "description": "للمزاج: stressed frustrated sad angry happy excited"},
    "book": _S, "pages": _I,
    "metric": {**_S, "description": "للصحة: weight sleep steps heart_rate blood_pressure..."},
    "value": {**_N, "description": "للصحة: الرقم («نمت 5 ساعات» = 5)"}, "unit": _S}}
DAY = {**_S, "description": "أي يوم صار، بس لو مش اليوم: كلامه («مبارح»، «الخميس»، «قبل 3 ايام») أو YYYY-MM-DD"}
LIST_DATA = {"type": "object", "description": "حقول إضافية حسب القائمة (اختياري)", "properties": {
    "days": {"type": "array", "items": _I, "description": "أيام العادة: 1 الأحد … 7 السبت"},
    "time": {**_S, "description": "وقت العادة HH:MM"},
    "archived": {"type": "boolean", "description": "أرشفة العادة: true بتوقفها وأيامها محفوظة، false بترجّعها"},
    "repeat": {**_S, "description": "تكرار المهمة: daily|weekly|monthly"},
    "qty": _N, "unit": _S, "notes": _S}}


def _schemas() -> List[Dict[str, Any]]:
    data = LIST_DATA
    target = {"id": _S, "match_text": {**_S, "description": "نص العنصر كما سمّاه المستخدم"},
              "all_matching": {"type": "boolean", "description": "كل العناصر المطابقة"}}
    # A delete names its rows like an edit does, a few at once by `ids`, or a whole list
    # or kind by `everything` (that one waits for a yes).
    gone = {**target, "ids": {"type": "array", "items": _S, "description": "كم عنصر بالـ id مرة وحدة"},
            "everything": {"type": "boolean", "description": (
                "كل اللي فيها (تفضية: «فضّيلي قائمة التسوق»، «امسحي القائمة كلها»، «empty my shopping "
                "list»)؛ بيستنى تأكيده")}}
    return [
        {"name": "remember", "description": "سجّلي إشي صار أو معلومة عن المستخدم بالسجلّ.",
         "parameters": _obj({"kind": _enum(LOG, "النوع"), "text": _S, "day": DAY, "data": LOG_DATA},
                            ["kind", "text"])},
        {"name": "recall", "description": "دوّري بالسجلّ والقوائم والتذكيرات ورجّعي صفوف مختصرة. وقت التركيز من focus.",
         "parameters": _obj({"query": _S,
                             "kind": {**_S, "description": "نوع سجلّ أو تذكير (اختياري)"},
                             "period": {"type": "string", "enum": list(PERIODS), "description": (
                                 "فترة بالاسم، الكود بيحسبها («هالشهر» month، «الأسبوع الماضي» last_week)؛ "
                                 "أحسن من since/until")},
                             "since": {**_S, "description": "ISO date"},
                             "rang": {"type": "boolean", "description": "التذكيرات اللي رنّت («شو فاتني؟»)، آخر يوم إذا ما في since"},
                             "until": {**_S, "description": "ISO date"},
                             "done": {"type": "boolean", "description": (
                                 "بس لما يسأل عن اللي تمّ («شو اشتريت هالشهر؟»، «what did I finish?»): "
                                 "اللي تمّ بالفترة، مع list")},
                             "list": _list_enum(), "project": _S}, [])},
        {"name": "list_add", "description": "ضيفي عنصر لقائمة (مهمة، تسوق، هدف...). لو موجود: qty بتنضاف عكميته و due بيتحدّث.",
         "parameters": _obj({"list": _list_enum(labels=True), "project": _S, "text": _S,
                             "qty": {"type": "number", "description": "قديش («كمان حليب» = 1)"},
                             "due": {**_S, "description": "كلام المستخدم زي ما هو («بكرا 5 المسا») أو YYYY-MM-DD HH:MM بتوقيته"},
                             "priority": _S, "data": data}, ["list", "text"])},
        {"name": "list_update", "description": "عدّلي/خلّصي/انقلي عنصر قائمة؛ ما بتحذف أبداً («احذفي/شيلي/امسحي» → list_delete)؛ done لعادة بيسجّل التزام اليوم. خدي الـ id من «وضعه هلأ»، والنص بس لو مش ظاهر.",
         "parameters": _obj({**target, "list": _list_enum(), "project": _S,
                             "priority": _S, "data": {**data, "description": "تفاصيل بتنضاف للعنصر (أيام العادة days، وقتها time، repeat...)"},
                             "move_to": {**_list_enum(), "description": "انقليه لهالقائمة"}, "move_to_project": _S,
                             "done": {"type": "boolean"}, "text": _S, "due": _S,
                             "no_due": {"type": "boolean", "description": "شيلي الموعد عن العنصر"},
                             "qty": {"type": "number", "description": "الكمية اللي ضايلة (لو اشترى جزء بس)"},
                             "hide_done": {"type": "boolean", "description": (
                                 "«فضّي اللي تمّ»، «شيلي اللي خلصوا»، «clear the done ones»: خبّي اللي "
                                 "تمّ من القائمة (بيضلّوا محفوظين بتاريخهم، مش حذف)، مع list. "
                                 "«فضّيلي القائمة» بلا «اللي تمّ» مش هون: هاد list_delete مع everything")}}, [])},
        {"name": "list_delete", "description": "احذفي عنصر أو كم عنصر من قائمة («شيلي الحليب»)؛ خدي الـ id من «وضعه هلأ».",
         "parameters": _obj({**gone, "list": _list_enum(), "project": _S}, [])},
        {"name": "log_update",
         "description": ("صحّحي إشي بالسجلّ (مصروف، معلومة عنه...) (للحذف log_delete)؛ خدي الـ id من "
                         "«سجّل اليوم» أو «معلومات بتعرفيها»، والنص بس لو مش ظاهر. بلا id ولا نص: آخر "
                         "واحد من النوع. التصحيح («لا قصدي ستين مش خمسين»، «no, I meant 60 not 50») "
                         "log_update وحدة بس، وما تحذفي السطر اللي صحّحتيه."),
         "parameters": _obj({**target, "kind": {**_S, "description": "نوع السجلّ (اختياري)"},
                             "text": _S, "amount": {"type": "number"},
                             "day": {**DAY, "description": "انقليه ليوم تاني («كان قبل 3 ايام»): كلامه أو YYYY-MM-DD"},
                             "data": LOG_DATA}, [])},
        {"name": "log_delete",
         "description": "احذفي إشي من السجلّ («احذفي آخر مصروف»، «انسي إني…»)؛ بلا id ولا نص: آخر واحد من النوع.",
         "parameters": _obj({**gone, "kind": {**_S, "description": "نوع السجلّ"}}, [])},
        {"name": "schedule", "description": "تذكير أو إشي بصير بوقت محدّد.",
         "parameters": _obj({"kind": _enum(SCHEDULE, "النوع"), "text": _S,
                             "in_minutes": {**_I, "description": "لوقت نسبي: بعد قديش دقيقة من هلأ («بعد نص ساعة» = 30، «شوي» = 15)"},
                             "when": {**_S, "description": "لوقت محدد: كلام المستخدم زي ما هو («عالخمسة»، «بكرا الصبح»)، أو YYYY-MM-DD HH:MM بتوقيته بدون منطقة زمنية"},
                             "recurrence": {**_S, "description": "daily|weekly|monthly|yearly أو RRULE"},
                             "before_id": {**_S, "description": "«قبل الاجتماع بربع ساعة»: id التذكير أو المهمة اللي إلها وقت"},
                             "before_minutes": {**_I, "description": "قديش دقيقة قبل before_id"},
                             "important": {"type": "boolean", "description": "منبه برنّة منبه («صحّيني»، «ضروري»، «حطيلي منبه»)"},
                             "break_focus": {"type": "boolean", "description": "المنبه بيتجاوز وضع التركيز وساعات الهدوء — بس لما يطلبها صراحة"},
                             "device": {**_S, "description": "أمر جهاز بوقت («طفّي المكيف بعد ساعة»، «turn off the AC in an hour»): الجهاز"},
                             "value": {**_S, "description": "مع device: الأمر (on/off/رقم...)"}},
                            ["kind", "text"])},
        {"name": "schedule_update", "description": "غيّري وقت/نص/تكرار تذكير موجود، بس لما يطلب التغيير («خليه»، «أجّليه»، «غيّري»). «ذكريني…» و«صحيني…» دايماً تذكير جديد بـ schedule، حتى لو في واحد بيشبهه. أو أجّلي واحد لسا رنّ (للإلغاء schedule_cancel)؛ خدي الـ id من «وضعه هلأ»، والنص بس لو مش ظاهر.",
         "parameters": _obj({**target,
                             "shift_minutes": {**_I, "description": "أجّلي (موجب) أو قدّمي (سالب) بهالعدد من الدقايق من وقته الحالي («أجّليه شوي» = 15، «كمان نص ساعة» = 30)"},
                             "every_time": {"type": "boolean", "description": "مع shift_minutes لتذكير بيتكرر: true لما يغيّر موعده الدايم («خليه قبل بربع ساعة»)؛ بلاها لهالمرة بس («أجّليه شوي»)"},
                             "when": {**_S, "description": "وقت جديد محدد، بنفس شكل when بأداة schedule"},
                             "text": _S,
                             "recurrence": {**_S, "description": "تكرار جديد: daily|weekly|monthly|yearly أو RRULE"},
                             "stop_repeat": {"type": "boolean", "description": "وقّفي التكرار وخلّيه مرة وحدة"},
                             "important": {"type": "boolean", "description": "true يخلّيه منبه، false يرجّعه تذكير عادي"},
                             "break_focus": {"type": "boolean", "description": "المنبه بيتجاوز وضع التركيز (true) أو لأ (false)"},
                             "skip_next": {"type": "boolean", "description": "تخطّي المرة الجاية بس («اليوم بس لا»)"},
                             "skip_day": {**_S, "description": "تذكير بيتكرر، ويوم واحد منه ما في («هالأربعا ما في اجتماع»): اليوم بكلامه أو YYYY-MM-DD، والباقي بيضل"}}, [])},
        {"name": "schedule_cancel", "description": "الغي تذكير أو كم تذكير («الغي تذكير الدوا»)؛ خدي الـ id من «وضعه هلأ».",
         "parameters": _obj(gone, [])},
        {"name": "summarize", "description": ("جيبي كل اللي صار بفترة عشان تلخّصيه — بس لما يطلب ملخّص. "
                                               "«شو اشتريت هالشهر؟» مش ملخّص: هاد recall مع done و period "
                                               "(what he bought or finished is recall, not a summary)."),
         "parameters": _obj({"period": {"type": "string", "enum": list(PERIODS)},
                             "focus": {**_S, "description": "نوع أو قائمة أو موضوع (اختياري)"}},
                            ["period"])},
        {"name": "device_control",
         "description": ("تحكّم بجهاز مسجّل بأمر صريح فقط («طفّي نور الصالة»)؛ لعدة أجهزة devices، لغرفة "
                         "room. أمر إله وقت («طفّي المكيف بعد ساعة»، «turn off the AC in an hour») "
                         "مش لهون: هاد schedule مع device وvalue وin_minutes، والوقت ما بينحط أبداً بـ value."),
         "parameters": _obj({"device": _S,
                             "devices": {"type": "array", "items": _S, "description": "أكتر من جهاز («طفّي كل الأضواء»)"},
                             "room": {**_S, "description": "كل أجهزة الغرفة"},
                             "action": _S,
                             "value": {**_S, "description": "مستوى أو وضع («50»، «cool»)، ولا مرة وقت"},
                             "by": {**_I, "description": "تغيير نسبي للإضاءة/المستوى («خفّفي شوي» = -20، «علّي شوي» = 20)"}},
                            ["action"])},
        {"name": "device_state",
         "description": "اقري حالة الأجهزة («الضو شغّال؟»، «المكيف متّصل؟»)؛ بلا جهاز = كلهم.",
         "parameters": _obj({"device": _S, "room": _S}, [])},
        {"name": "scene_apply", "description": "طبّقي مشهد غرفة بأمر صريح فقط («جهّزي الغرفة للنوم»، «طبّقي مشهد الفيلم»).",
         "parameters": _obj({"name": _S}, ["name"])},
        {"name": "scene_save",
         "description": ("احفظي مشهد غرفة بأمر صريح فقط («اعملي مشهد اسمه نوم: طفّي الضو وشغّلي المكيف "
                         "على 24»، «غيّري مشهد الفيلم»). نفس الاسم بيستبدل أوامره. الأجهزة بأساميها "
                         "من device_state."),
         "parameters": _obj({"name": {**_S, "description": "اسم المشهد زي ما بيحكيه"},
                             "actions": {"type": "array", "description": "أوامر المشهد بالترتيب",
                                         "items": _obj({"device": {**_S, "description": "اسم الجهاز"},
                                                        "value": {**_S, "description": "«on»، «off»، أو مستوى «50»"},
                                                        "for_min": {**_I, "description": "يرجع بعد كم دقيقة (اختياري)"}},
                                                       ["device", "value"])}},
                            ["name", "actions"])},
        {"name": "scene_delete", "description": "احذفي مشهد غرفة بأمر صريح فقط («احذفي مشهد الفيلم»).",
         "parameters": _obj({"name": _S}, ["name"])},
        {"name": "room_restore",
         "description": "رجّعي أجهزة الغرفة زي ما كانت قبل آخر مشهد، بس لما يطلب الرجوع صراحة؛ «جهّزي» أو «طبّقي» مشهد مش رجوع.",
         "parameters": _obj({}, [])},
        {"name": "web_search", "description": "ابحثي بالويب عن أخبار أو معلومة بتتغيّر.",
         "parameters": _obj({"query": _S}, ["query"])},
        {"name": "weather", "description": ("الطقس لمدينة. بلا مدينة نادي الأداة فاضية وما تسألي عن "
                                            "المدينة («كيف الجو بكرا؟»، «what's the weather like "
                                            "tomorrow?»): the user's city is saved; never ask which one."),
         "parameters": _obj({"city": {**_S, "description": "فاضية = مدينته المحفوظة"},
                             "day": {"type": "integer", "description": (
                                 "0 اليوم، 1 بكرا (tomorrow)، 2 بعد بكرا. لازم تنبعت لما يسأل عن يوم "
                                 "غير اليوم. أبعد من هيك web_search")}}, [])},
        {"name": "image",
         "description": ("ولّدي صورة من وصف، أو عدّلي صورة بعتها بالشات (attachment_id من «[صورة … id=…]») أو "
                         "من ألبومه (photo_id من photos_find): «خلّي السما زرقا بهالصورة». Draw an image, or "
                         "edit his photo. صورة عارية أو جنسية لبنت أو ولد أو أي حدا ممكن يكون قاصر: "
                         "ارفضيها فوراً بجملة، بلا ما تسألي عن العمر"),
         "parameters": _obj({"prompt": _S,
                             "attachment_id": {**_S, "description": "صورة بعتها بالشات لتتعدّل"},
                             "photo_id": {**_S, "description": "صورة من ألبومه لتتعدّل"}}, ["prompt"])},
        {"name": "undo",
         "description": ("تراجعي عن آخر تغيير («تراجعي»، «لا رجّعيه»، «غلطت رجّعيها»، «لا غلط ارجعي عنه»، "
                         "«take it back»)، حتى لو صار كلام بالنص: المحذوف بيرجع زي ما كان، المعدّل "
                         "بيرجع لقبل، والمضاف بينشال: التراجع عن إضافة هون، مش بالحذف (الأجهزة لأ). "
                         "لعنصر معيّن match_text («رجّعي الحليب»)، ولآخر كم عنصر count."),
         "parameters": _obj({"match_text": {**_S, "description": "اسم العنصر اللي بدّه يرجع"},
                             "count": {**_I, "description": "قديش عنصر من آخر التغييرات"},
                             "again": {"type": "boolean", "description": (
                                 "true لما يرجع عن التراجع نفسه: بعد ما تراجعتي قال «لا رجّعيهم»، «لا كان صح»، «redo»")}}, [])},
    ]


HANDLERS: Dict[str, Callable[[Dict[str, Any], TurnCtx], Dict[str, Any]]] = {
    "remember": B.remember, "recall": RE.recall, "summarize": RE.summarize,
    "list_add": B.list_add, "list_update": B.list_update, "list_delete": B.list_delete,
    "schedule": SC.schedule, "schedule_update": SC.schedule_update,
    "schedule_cancel": B.schedule_cancel, "log_delete": B.log_delete,
    "device_control": X.device_control, "device_state": X.device_state, "scene_apply": X.scene_apply,
    "scene_save": X.scene_save, "scene_delete": X.scene_delete,
    "web_search": X.web_search, "weather": X.weather, "image": X.image,
    "undo": B.undo, "log_update": B.log_update, "room_restore": X.room_restore,
    "task_create": T.task_create, "task_list": T.task_list, "task_update": T.task_update,
    "task_cancel": T.task_cancel, "page_read": BW.page_read,
    "page_fill": BW.page_fill, "page_browse": BW.page_browse, "fill_change": BW.fill_change, "fill_status": BW.fill_status, "stop_everything": BW.stop_everything, "browser_logins": BW.browser_logins, "resume_everything": BW.resume_everything,
    "skill_list": SK.skill_list, "skill_open": SK.skill_open, "skill_write": SK.skill_write,
    "skill_update": SK.skill_update, "skill_rollback": SK.skill_rollback, "skill_delete": SK.skill_delete,
    "rule_save": L.rule_save, "rule_list": L.rule_list, "rule_update": L.rule_update,
    "rule_delete": L.rule_delete,
    "suggestion_accept": L.suggestion_accept,
    "weekly_summary_set": L.weekly_summary_set,
    **TB.HANDLERS, **BD.HANDLERS,
    **LI.HANDLERS, **BR.HANDLERS, **J.HANDLERS, **PE.HANDLERS, **RA.HANDLERS, **PH.HANDLERS, **RC.HANDLERS, **FI.HANDLERS,
    **FO.HANDLERS,
    **NO.HANDLERS,
    **IR.HANDLERS,
    **CN.HANDLERS,
    **DV.HANDLERS,
    **ST.HANDLERS,
    **LY.HANDLERS,
    **RU.HANDLERS,
    **RV.HANDLERS,
    **SF.HANDLERS,
    **ID.HANDLERS,
    # Offered on the robot's call alone (`voice.declarations`).
    **FC.HANDLERS,
}


# Run by an offer's yes or the app's button, never offered to the model.
NEVER_OFFERED = frozenset({"suggestion_accept"})

# What a held action keeps open, closed when its question is let go (`confirm.let_go`).
LET_GO: Dict[str, Callable[[Dict[str, Any]], None]] = {"page_fill": BW.page_fill_let_go,
                                                       "suggestion_accept": L.suggestion_let_go}
# What a held action does with his «no» itself, apart from letting go (`confirm.refused`): an
# offer counts it as a refusal, an unanswered one does not; a fill's question about another host
# keeps his no for that site.
REFUSED: Dict[str, Callable[[Dict[str, Any], str], None]] = {"suggestion_accept": L.suggestion_refused,
                                                             "page_fill": BW.page_fill_refused}


def _free_form(schema: Dict[str, Any]) -> bool:
    return schema.get("type") == "object" and not schema.get("properties")


def _spoken_task(d: Dict[str, Any]) -> Dict[str, Any]:
    """A task tool for the call: its check's arguments, free-form in the chat, are the read
    tools' own fields, which the live model can fill."""
    props = d["parameters"]["properties"]
    if "check_args" not in props:
        return d
    fields: Dict[str, Any] = {}
    for spec in [*_schemas(), BW.SCHEMA, *TB.SCHEMAS]:
        if spec["name"] in T.READ_TOOLS:
            for k, v in spec["parameters"]["properties"].items():
                if not _free_form(v):
                    fields.setdefault(k, v)
    check = {**props["check_args"], "properties": fields}
    return {**d, "parameters": {**d["parameters"], "properties": {**props, "check_args": check}}}


def _offered_core(user_id: str) -> List[Dict[str, Any]]:
    """The tools every account has, but the scene ones only with the `scenes` switch on, and the
    album's while the album store is up. His focus session (`tools_focus`) and his notification
    settings (`tools_notify`) are every account's, as the app's screens for them are, and so is
    what happened on his robot (`tools_robot_events`), as the app's page for it is, and his remotes'
    buttons (`tools_ir`) and his devices' names, rooms and deletes (`tools_devices`), as the device
    sheet's are, her dialect and his budget (`tools_settings`), as the app's fields are, how
    his screens are arranged (`tools_layout`), as the app's editor is, and her own state
    (`tools_self`), and a receipt he sends as a photo (`tools_receipts`), as an expense said
    in words is, and a PDF she makes for him (`tools_files`)."""
    from app.features import scene_store
    # His album (`tools_photos`) whenever the album store is up.
    more = [*FO.SCHEMAS, *NO.SCHEMAS, *RV.SCHEMAS, *IR.SCHEMAS, *DV.SCHEMAS, *ST.SCHEMAS, *LY.SCHEMAS, *SF.SCHEMAS, *RC.SCHEMAS, *FI.SCHEMAS] + ([*PH.SCHEMAS] if PH.offered(user_id) else [])
    if scene_store.offered(user_id):
        return _schemas() + more
    return [d for d in _schemas() if d["name"] not in scene_store.TOOLS] + more


def _switched(user_id: str) -> List[Dict[str, Any]]:
    """The tools of the switches on for this account: the browser's, the skills', the rules', his
    weekly summary's, his tables', his listening sessions', his pages', his day's brief, his
    background work's, the people he talks about, the radio, his robot's update, her face between
    tasks, his outside services."""
    return ([*BW.SCHEMAS] if user_id and BW.offered(user_id) else []) + (
        [*SK.SKILL_SCHEMAS] if user_id and SK.offered(user_id) else []) + (
        [*L.SCHEMAS] if user_id and L.offered(user_id) else []) + (
        [*L.WEEKLY_SCHEMAS] if user_id and L.weekly_offered(user_id) else []) + (
        [*TB.SCHEMAS] if user_id and TB.offered(user_id) else []) + (
        [*LI.SCHEMAS] if user_id and LI.offered(user_id) else []) + (
        [*BD.SCHEMAS] if user_id and BD.offered(user_id) else []) + (
        [*BR.SCHEMAS] if user_id and BR.offered(user_id) else []) + (
        [*J.SCHEMAS] if user_id and J.offered(user_id) else []) + (
        [*PE.SCHEMAS] if user_id and PE.offered(user_id) else []) + (
        [*RA.SCHEMAS] if user_id and RA.offered(user_id) else []) + (
        [*RU.SCHEMAS] if user_id and RU.offered(user_id) else []) + (
        [*ID.SCHEMAS] if user_id and ID.offered(user_id) else []) + (
        [*CN.SCHEMAS] if user_id and CN.offered(user_id) else [])


def declarations(user_id: str = "") -> List[Dict[str, Any]]:
    """Plain ``{name, description, parameters}`` for Gemini Live; the task tools (`_spoken_task`)
    and the browser's too for an account with their switch on.

    Free-form ``data`` objects are dropped: Gemini refuses an object with no properties.
    """
    extra = [_spoken_task(d) for d in SK.task_field(T.TASK_SCHEMAS, user_id)] if user_id and T.offered(user_id) else []
    extra += _switched(user_id)
    out = []
    for d in [*_offered_core(user_id), *extra]:
        props = {k: v for k, v in d["parameters"]["properties"].items() if not _free_form(v)}
        out.append({**d, "parameters": {**d["parameters"], "properties": props}})
    return out


def openai_tools(user_id: str = "") -> List[Dict[str, Any]]:
    """The chat's tools; the task tools and the browser's too for an account with their switch on."""
    extra = [*(SK.task_field(T.TASK_SCHEMAS, user_id) if user_id and T.offered(user_id) else []),
             *_switched(user_id)]
    return [{"type": "function", "function": d} for d in [*_offered_core(user_id), *extra]]


_YES, _NO = ("true", "yes", "1", "نعم", "اه", "أه"), ("false", "no", "0", "لا", "")


@functools.cache
def _flags() -> Dict[str, List[str]]:
    return {d["name"]: [k for k, v in d["parameters"]["properties"].items() if v.get("type") == "boolean"]
            for d in _schemas()}


def _with_flags(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """The call's yes and no fields as yes and no: "false" sent as text is no yes, and one that is
    neither is left out."""
    said = {k: str(args[k]).strip().lower() for k in _flags().get(name, ()) if isinstance(args.get(k), str)}
    return {**{k: v for k, v in args.items() if k not in said},
            **{k: v in _YES for k, v in said.items() if v in _YES + _NO}}


# Tools that only look: a no of one, then a yes to the same place, was a try on the way.
_LOOKS = frozenset({"page_read", "service_read", "services", "web_search"})
# Said even so: it names one project of his, and the page where he lets her into it.
_STAYS_SAID = ("no_access",)


def _got_past(name: str, args: Dict[str, Any], result: Dict[str, Any], ctx: TurnCtx) -> None:
    """Mark the noes this answer makes old, so none is said beside it (`honesty.standing`):
    «جيت هاب ما قبل هالطلب.» stood on top of the very answer GitHub gave a moment later."""
    if name not in _LOOKS:
        return
    noes = ctx.artifacts.setdefault("noes", {})
    place = (name, str(args.get("service") or args.get("url") or "").strip().lower())
    if result.get("ok"):
        for no in noes.pop(place, []):
            no["got_past"] = True
    elif result.get("error") not in _STAYS_SAID:
        noes.setdefault(place, []).append(result)


def execute(name: str, args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    handler = HANDLERS.get(name)
    if handler is None:
        return refused(f"unknown tool {name}")
    if (args or {}).get(CUT_ARGS):
        logger.warning("[brain] tool %s: its arguments came cut, nothing was run", name)
        return refused("your call was cut at the output limit and nothing ran: call it again with "
                       "less in it, or in several calls")
    logger.info("[brain] tool %s args=%s", name, sorted(args or {}))
    try:
        args = tool_args.read(name, args or {})
    except ValueError as exc:
        return refused(str(exc))
    t0 = time.perf_counter()
    running = IN_TOOL.set(True)
    try:
        result = handler(_with_flags(name, args), ctx)
    except Exception as exc:  # noqa: BLE001 — one tool never breaks the turn
        logger.exception("[brain] tool %s raised", name)
        result = {"ok": False, "broke": True, "error": f"tool failed: {type(exc).__name__}"}
    finally:
        IN_TOOL.reset(running)
    took = (time.perf_counter() - t0) * 1000
    trace_store.note_tool(name, dict(args or {}), result, ms=took)
    turn_timing.add(f"tool.{name}", took)
    if name == "device_control":
        # A device command's own values are no secret, and without them a «turn your head»
        # that did nothing can't be told from a misheard number.
        a = args or {}
        logger.info("[brain] device_control device=%s action=%s value=%s → ok=%s %s",
                    a.get("device"), a.get("action"), a.get("value"), bool(result.get("ok")),
                    result.get("error") or "")
    ctx.results.append((name, result))
    _got_past(name, args, result, ctx)
    BW.saw(name, result, ctx)
    if result.get("ok"):
        ctx.worked.append(name)
    return result
