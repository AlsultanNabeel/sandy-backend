"""Her face between tasks, as brain tools (`features/idle_life`): `coming_home` lets her know he
is on his way home, so her face looks at the door while he comes and greets him when he is back,
or that he is home now, or that he is not coming after all; `birthday_set` keeps his birthday so
her face celebrates it; `idle_moves` is his control over her moves (on, off, how often, quiet for
a while, a move now, her moves as she talks on or off, where they stand), the same settings the
app's page shows (`/api/idle`); `face_move` is a move of hers that goes with what is said (a yawn
at his good night, a giggle at a joke), which she calls on her own as she talks. With the
``idle_life`` switch on, in the chat and on the call (`tools._switched`).

No question first: nothing leaves his account, and only her own face changes.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List

from app.brain import lang
from app.brain.ctx import TurnCtx, refused
from app.brain.when import local_text
from app.features import idle_life, idle_moves
from app.utils.time import zone_for

# How far ahead «I'll be home in …» may be.
MINUTES_MAX = 12 * 60

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "coming_home",
     "description": ("لما يقول إنه بالطريق عالبيت («أنا جاي»، «بوصل بعد نص ساعة») state=on_way مع minutes إذا "
                     "قال قديش؛ لما يقول إنه وصل («وصلت») state=arrived؛ لما يقول إنه مش جاي state=cancel. "
                     "وجهك عالروبوت بيستناه وبيرحّب فيه. Only his own way home, never someone else's."),
     "parameters": {"type": "object", "properties": {
         "state": {"type": "string", "enum": ["on_way", "arrived", "cancel"]},
         "minutes": {"type": "integer", "description": f"مع on_way: بعد قديش دقيقة بيوصل، من 1 لـ {MINUTES_MAX}"}},
         "required": ["state"]}},
    {"name": "birthday_set",
     "description": ("لما يقلك عيد ميلاده هو («عيد ميلادي ٣ أيار») month و day؛ لما يطلب تنسيه clear=true. "
                     "وجهك عالروبوت بيحتفل فيه. Only his own birthday; someone else's goes to person_note."),
     "parameters": {"type": "object", "properties": {
         "month": {"type": "integer", "description": "من 1 لـ 12"},
         "day": {"type": "integer", "description": "من 1 لـ 31"},
         "clear": {"type": "boolean"}},
         "required": []}},
    {"name": "idle_moves",
     "description": ("حركاتك الصغيرة عالروبوت بين المهام. action=off لما يقول وقّفي حركاتك، on لترجع؛ "
                     "pace مع pace=calm (أقل) أو normal أو lively (أكتر) أو always (طول الوقت، الافتراضي)؛ mute مع minutes لما يقول اهدي شوي؛ "
                     "unmute؛ talk_on أو talk_off لما يقول تتحركي أو لا مع كلامك؛ play لما يقول اعملي حركة، مع move إذا سمّاها (من moves بـ status)؛ "
                     "try مع moment لما يطلب يشوف لحظة من لحظاتك هلأ (ملل، ترحيب، استنا، الساعة، الجاي، الطقس، التاريخ، "
                     "عيد الميلاد، رمضان، العيد، راس السنة، حركة جديدة)؛ status لما يسأل شو حركاتك أو شو وضعها."),
     "parameters": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["status", "on", "off", "pace", "mute", "unmute", "talk_on", "talk_off",
                                             "play", "try"]},
         "pace": {"type": "string", "enum": list(idle_life.PACES)},
         "minutes": {"type": "integer", "description": f"مع mute: من 1 لـ {idle_life.MUTE_MAX_MIN}"},
         "move": {"type": "string", "enum": list(idle_moves.QUIRKS)},
         "moment": {"type": "string", "enum": list(idle_life.MOMENTS)}},
         "required": ["action"]}},
    {"name": "face_move",
     "description": ("حركة من حركاتك عالروبوت مع كلامك، استعمليها كتير لحالك لما تناسب اللي انحكى، بلا ما تحكي عنها: "
                     "تصبح ع خير أو تعبان بالليل → yawn أو sleep (لما يقلك تصبحي ع خير أو روحي نامي → sleep)؛ "
                     "نكتة أو شي بضحك → giggle؛ برد أو شتا → shiver أو blanket؛ مفاجأة → startle؛ "
                     "موافقة → nod؛ مدح أو غزل → shy؛ سؤال صعب → think أو wonder؛ خبر حلو → dance أو bounce؛ "
                     "مناسبة أو نجاح → party؛ رجع عالبيت → welcome؛ ملل → fly أو bubble؛ "
                     "تعب أو زهق → sigh؛ شي غريب → side_eye أو cross_eyed؛ لفّة أو دوخة → dizzy. "
                     "Never in place of an answer; one move per reply at most."),
     "parameters": {"type": "object", "properties": {
         "move": {"type": "string", "enum": list(idle_life.TALK_MOVES)}},
         "required": ["move"]}},
]


def offered(user_id: str) -> bool:
    return idle_life.offered(user_id)


def coming_home(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("off")
    state = str(args.get("state") or "")
    if state == "on_way":
        minutes = args.get("minutes")
        try:
            minutes = int(minutes) if minutes not in (None, "") else None
        except (TypeError, ValueError):
            return refused("bad_minutes")
        if minutes is not None and not 1 <= minutes <= MINUTES_MAX:
            return refused("bad_minutes")
        idle_life.coming(minutes)
        return {"ok": True, "state": state, "reply": lang.say("idle_coming_on")}
    if state == "arrived":
        sent = idle_life.welcome(ctx.user_id)
        return {"ok": True, "state": state, "welcomed": bool(sent), "reply": ""}
    if state == "cancel":
        idle_life.not_coming()
        return {"ok": True, "state": state, "reply": lang.say("idle_coming_off")}
    return refused("bad_state")


def birthday_set(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("off")
    if str(args.get("clear") or "").strip().lower() in ("true", "1", "yes"):
        idle_life.forget_birthday()
        return {"ok": True, "cleared": True, "reply": lang.say("idle_birthday_gone")}
    try:
        month, day = int(args.get("month")), int(args.get("day"))
        date(2024, month, day)   # a leap year, so 29 February is a real day
    except (TypeError, ValueError):
        return refused("bad_date")
    idle_life.set_birthday(month, day)
    return {"ok": True, "month": month, "day": day,
            "reply": lang.say("idle_birthday_kept", day=lang.number(day),
                              month=lang.MONTHS[lang.current()][month - 1])}


def _label(move: str) -> str:
    return lang.say(f"idle_move_{move}")


def idle_moves(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("off")
    action = str(args.get("action") or "")
    try:
        if action == "on":
            idle_life.configure(on=True)
            return {"ok": True, "on": True, "reply": lang.say("idle_moves_on")}
        if action == "off":
            idle_life.configure(on=False)
            return {"ok": True, "on": False, "reply": lang.say("idle_moves_off")}
        if action == "pace":
            pace = str(args.get("pace") or "")
            idle_life.configure(pace=pace)
            return {"ok": True, "pace": pace, "reply": lang.say(f"idle_moves_pace_{pace}")}
        if action == "mute":
            idle_life.configure(mute_minutes=int(args.get("minutes") or 60))
            until = idle_life.settings(ctx.user_id)["muted_until"]
            local = until.astimezone(zone_for(ctx.user_id))
            return {"ok": True, "muted_until": local_text(until),
                    "reply": lang.say("idle_moves_muted", time=lang.clock(local.hour, local.minute))}
        if action == "unmute":
            idle_life.configure(unmute=True)
            return {"ok": True, "reply": lang.say("idle_moves_unmuted")}
        if action in ("talk_on", "talk_off"):
            idle_life.configure(talk=action == "talk_on")
            return {"ok": True, "talk": action == "talk_on", "reply": lang.say(f"idle_moves_{action}")}
    except (TypeError, ValueError):
        return refused("bad_value")
    if action == "play":
        status, move = idle_life.play(ctx.user_id, str(args.get("move") or "") or None)
        if status != "ok":
            return refused(status)
        return {"ok": True, "move": move, "reply": lang.say("idle_moves_played", move=_label(move))}
    if action == "try":
        status, moment = idle_life.try_moment(ctx.user_id, str(args.get("moment") or ""))
        if status != "ok":
            return refused(status)
        return {"ok": True, "moment": moment, "reply": lang.say("idle_moment_shown")}
    if action == "status":
        got = idle_life.settings(ctx.user_id)
        muted = got["muted_until"]
        return {"ok": True, "on": got["on"], "pace": got["pace"], "talk": got["talk"], "robot": got["robot"],
                "muted_until": local_text(muted) or None, "birthday": got["birthday"],
                "coming": bool(got["coming"]), "days": got["days"], "moments": got["moments"],
                "moves": [{"move": m["name"], "name": _label(m["name"]), "unlocked": m["unlocked"],
                           "day": m["day"]} for m in got["moves"]]}
    return refused("bad_action")


def face_move(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """Her move with what is said: nothing to say about it, so no reply."""
    if not offered(ctx.user_id):
        return refused("off")
    status, move = idle_life.react(ctx.user_id, str(args.get("move") or ""))
    if status != "ok":
        return refused(status, reply="")
    return {"ok": True, "move": move, "reply": ""}


HANDLERS = {"coming_home": coming_home, "birthday_set": birthday_set, "idle_moves": idle_moves,
            "face_move": face_move}
