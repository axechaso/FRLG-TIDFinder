"""English FireRed player keyboard. All movement remains inside the character grid."""
from __future__ import annotations
from dataclasses import dataclass
from functools import lru_cache
from experiments.switch_sequence import FPS

PAGES=("ABCDEF..GHIJKL..MNOPQRS.TUVWXYZ.","abcdef..ghijkl..mnopqrs.tuvwxyz.","01234.56789.")
BUTTONS=("A","PLUS","MINUS","DUP","DDOWN","DLEFT","DRIGHT")
HOLD=42
GENDERS={"male":"男","female":"女"}


def check_gender(value):
    if not isinstance(value,str) or value not in GENDERS:
        raise ValueError("主角性别应选择男或女。")
    return value


def gender_byte(value):
    return int(check_gender(value)=="female")


def gender_arg(value):
    return check_gender({"男":"male","女":"female","m":"male","f":"female"}.get(value,value))


def check(text):
    if not isinstance(text,str) or not text.isascii() or not text.isalnum() or not 1<=len(text)<=7:
        raise ValueError("英文主角名请填写 1–7 位英文字母或数字。")
    return text


def encode(text):
    def value(k):
        return ord(k)+ (0xBB-65 if k.isupper() else 0xD5-97 if k.islower() else 0xA1-48)
    return bytes(value(k) for k in check(text))+b"\xff"


def decode(raw):
    if not isinstance(raw,(bytes,bytearray)) or len(raw)!=8 or 0xff not in raw:
        raise ValueError("游戏里的主角名字段无效。")
    data=bytes(raw).split(b"\xff",1)[0]
    chars=[]
    for value in data:
        if 0xBB<=value<=0xD4:chars.append(chr(value-0xBB+65))
        elif 0xD5<=value<=0xEE:chars.append(chr(value-0xD5+97))
        elif 0xA1<=value<=0xAA:chars.append(chr(value-0xA1+48))
        else:raise ValueError("游戏里的主角名不在当前英文路线支持范围内。")
    return check("".join(chars))


def keys(text):
    x=y=page=0
    for i,k in enumerate(check(text)):
        dest=0 if k.isupper() else 1 if k.islower() else 2
        while page!=dest:
            yield "MINUS"
            page=(page+1)%3
            if page==2:x=min(x,5)
        col=6 if page==2 else 8
        ty,tx=divmod(PAGES[page].index(k),col)
        for _ in range(abs(tx-x)):yield "DRIGHT" if x<tx else "DLEFT"
        dy=(ty-y)%4
        for _ in range(min(dy,4-dy)):yield "DDOWN" if dy<=2 else "DUP"
        yield "A"
        x,y=tx,ty
    yield "PLUS"


@dataclass(frozen=True)
class Chunk:
    events:tuple

    @property
    def start(self):return self.events[0][0]

    def command(self):
        seq=["W100"]
        last=0
        for f,key in self.events:
            if key not in BUTTONS:raise ValueError("无效的取名按键。")
            ms=round((f-self.start)*1000/FPS)
            if ms<last:raise ValueError("取名按键重叠。")
            if ms>last:seq.append(f"W{ms-last}")
            seq.extend(("+"+key,"W42","-"+key))
            last=ms+HOLD
        if not 1<=len(self.events)<=10 or last>4500:raise ValueError("取名段过长。")
        return "clickSeq "+",".join(seq),(100+last)/1000


@lru_cache(maxsize=256)
def script(text):
    # The first key enters the keyboard. Wait at least 90 ticks before typing.
    chunks=[]
    chunk=[(0,"A")]
    f=90
    for key in keys(text):
        if len(chunk)==10 or f-chunk[0][0]>238:
            chunks.append(Chunk(tuple(chunk)))
            chunk=[]
            f+=38
        chunk.append((f,key))
        f+=48 if key=="MINUS" else 40 if key=="A" else 13
    chunks.append(Chunk(tuple(chunk)))
    return tuple(chunks)


def minimum(text):
    return max(180,script(text)[-1].events[-1][0]+50)


def steps(text):
    return tuple(pair for block in script(text) for pair in block.events)


@lru_cache(maxsize=256)
def controls(text):
    route=steps(text)
    return (next(frame for frame,key in route[1:] if key=="A"),route[-1][0],
            tuple(frame for frame,key in route if key=="MINUS"))


def events(text,f2):
    if type(f2)!=int or not minimum(text)<=f2<=36000:
        raise ValueError(f"这个名字至少需要 F2 {minimum(text)} 帧。")
    return steps(text)+((f2,"A"),)

