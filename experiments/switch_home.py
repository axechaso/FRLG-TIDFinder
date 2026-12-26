"""Guarded relaunch for a locally calibrated Switch. No account switching."""
import json
from switch_usb import DATA,StopTest
from experiments import switch_soft as soft


DEVICE=DATA/"cold-home-local.json"
# Only compare fixed regions for the active game, close dialog, and player.
AREAS={"home":(109,195,251,195),"close":(267,200,730,330),
       "closed":(109,195,251,250),"choose":(22,324,1230,58),
       "player":(205,428,131,132)}


def fingerprint(im,kind):
    x,y,w,h=AREAS[kind]
    return [im.pixelColor(a,b).rgb()&0xffffff
            for a in range(x,x+w,10) for b in range(y,y+h,10)]


def similar(a,b):
    if not a or len(a)!=len(b):return False
    def changed(x,y):
        return any(abs(((x>>k)&255)-((y>>k)&255))>24 for k in (0,8,16))
    return sum(changed(x,y) for x,y in zip(a,b))/len(a)<=.04


def snapshot(link):
    from PySide6.QtGui import QImage
    img=QImage.fromData(link._request("pixelPeek",limit=0x200000))
    if img.width()!=1280 or img.height()!=720:raise StopTest("无法确认主机画面。")
    return img


def matches_profile(im):
    active=[]
    for slot in range(8):
        colors=[im.pixelColor(45+150*slot+x,420) for x in range(10,130,5)]
        if sum(c.green()-c.red()>65 and c.blue()-c.red()>65 for c in colors)>=14:
            active.append(slot+1)
    return active==[2]


def relaunch(trial,player=None):
    if not DEVICE.is_file():
        raise StopTest("本机没有绑定 HOME 界面。可手动重开，在片头开始检测。")
    data=json.loads(DEVICE.read_text(encoding="utf8"))
    if data.get("title")!=soft.EN_FR or data.get("slot")!=2:
        raise StopTest("本机没有匹配的游戏与用户绑定。")
    def screen(name):
        img=snapshot(trial.link)
        if not similar(fingerprint(img,name),data[name]):
            raise StopTest(f"画面 {name} 与本机绑定不同，已停止。")
        return img
    def press(key,seconds):
        trial.pause()
        trial.link.control=True
        trial.link._request(f"clickSeq +{key},W135,-{key}")
        trial.pause(seconds)
    trial.identify_cold()
    f,when=trial.sample_at()
    if soft.on_menu(f,0):pass
    elif (f.ptr in soft.STARTS and 0x08133229<=f.ptr<soft.PROMPT and not f.held
          and f.s.tasks[4:8]==b"\x01\xfe\xff\x00" and
          f.s.word==getattr(trial,"recovery_seed",None)):
        trial.report("已核对开场剧情和目标 seed，从这里重新启动。")
    elif (f.ptr==soft.PROMPT and not f.held and
          getattr(trial,"skipped_prompt_word",None)==f.s.word):
        trial.report("已核对本次跳过的取名提示。")
        trial.skipped_prompt_word=None
    elif f.ptr==soft.PAGE and f.s.tasks[4:8]==b"\x01\xfe\xff\x00" and not f.held:
        trial.report("已识别新游戏说明末页，从这里重开。")
    elif f.ptr==soft.KEYBOARD and f.s.stage=="名字确认":
        if trial.confirm_result(soft.KEYBOARD,expected_name=player)!=f.s.word:raise StopTest("名字确认框变化。")
    else:raise StopTest("请停在普通存档主菜单的 CONTINUE 或本工具的主角名确认框。")
    trial.guard()
    trial.link.control=True
    trial.link._request("release X")
    trial.pause(.82)
    fresh,when=trial.sample_at()
    if fresh.ptr!=f.ptr or fresh.s.word!=f.s.word or fresh.held or fresh.s.stage!=f.s.stage:
        raise StopTest("原画面或手柄状态发生变化。")
    trial.report("已核对当前游戏，准备关闭软件。")
    press("HOME",1.6)
    screen("home")
    trial.guard()
    press("X",.85)
    screen("close")
    trial.guard()
    press("A",3.8)
    screen("closed")
    press("A",1.65)
    choice=screen("choose")
    if not matches_profile(choice) or not similar(fingerprint(choice,"player"),data["player"]):
        raise StopTest("当前高亮用户与绑定的第二个用户不同，已停在选择界面。")
    trial.report("已核对原用户，重新启动软件。")
    press("A",5.35)

