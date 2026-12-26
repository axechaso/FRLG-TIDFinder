-- FRLG-F1F2.lua | read-only GBA monitor for desktop mGBA.
-- Load before the last Pikachu page. Only the three measured builds below.
-- F = next input index. F1 and F2 use actual button frames, not fade endpoints.
-- Console: ftbase() or ftbase(972), ftnow(), fthud(), ftreset().

if FRLGTidFrames and FRLGTidFrames.refresh then
    FRLGTidFrames.refresh()
    return
end

local S = {panel=console:createBuffer("FRLG F1 F2")}
FRLGTidFrames = S
S.panel:setSize(44, 15)

-- GBA header product code, revision, task 0, intro page, naming fade,
-- keyboard input. Function pointers include the Thumb bit.
local profiles = {
    [0x4A525042]={name="FR JP 1.0", rev=0, task=0x030050D0, intro=0x0812FCB9,
                  enter=0x08130BC9, keyboard=0x0809ECD1},
    [0x4A475042]={name="LG JP 1.0", rev=0, task=0x030050D0, intro=0x0812FC91,
                  enter=0x08130BA1, keyboard=0x0809ECA5},
    [0x45525042]={name="FR US 1.1", rev=1, task=0x03005090, intro=0x0812F521,
                  enter=0x0813042D, keyboard=0x0809F281}
}

local function clearName()
    S.entry, S.finish, S.tid = nil, nil, nil
    S.presses, S.accepted, S.aKeys, S.startKeys = {}, {}, {}, {}
end

local function clearRun()
    clearName()
    S.base, S.seen, S.timer = nil, nil, nil
end

local function identify()
    S.game = nil
    if not emu then return end
    local profile = profiles[emu:read32(0x080000AC)]
    if profile and emu:read8(0x080000BC) == profile.rev then S.game = profile end
end

local function trim(list, cutoff)
    while #list > 0 and list[#list] >= cutoff do table.remove(list) end
end

local function sync(now)
    -- On rewind, discard measurements belonging to the abandoned future.
    if S.seen and now < S.seen then
        if S.base and now <= S.base then clearRun() end
        if S.entry and now <= S.entry then clearName() end
        if S.finish and now < S.finish + 25 then S.finish, S.tid = nil, nil end
        if S.entry then
            local cut = now - S.entry
            trim(S.presses, cut)
            trim(S.accepted, cut)
            trim(S.aKeys, cut)
            trim(S.startKeys, cut)
        end
        S.timer = nil
    end
    S.seen = now
end

local function sample(n)
    local p = S.game
    if not p then return end
    local task = emu:read32(p.task)
    local timer = emu:read16(0x04000106) == 0x80
    -- The last page starts a 24-count fade on the frame after the input.
    if task == p.intro and emu:read16(p.task + 38) == 24 then
        clearName()
        S.base = n - 1
    end
    -- In all supported builds Timer 1 starts 27 frames after the A press.
    -- Restrict to the player-name transition, as Timer 1 has other uses.
    if task == p.enter and timer and S.timer == false then
        clearName()
        S.entry = n - 27
        if S.base and S.base > S.entry then S.base = nil end
    end
    if task == p.keyboard and S.entry and not S.finish then
        local b = n - S.entry
        local keys = emu:read16(p.task - 0x1F72) -- gMain.newKeys
        local event = emu:read16(p.task + 10)  -- keyboard task input event
        local selectDown = math.floor(keys / 4) % 2 == 1
        if selectDown then
            table.insert(S.presses, b)
            if event == 8 then table.insert(S.accepted, b) end
        end
        if event == 5 and keys % 2 == 1 then table.insert(S.aKeys, b) end
        if event == 9 and math.floor(keys / 8) % 2 == 1 then table.insert(S.startKeys, b) end
        if not timer and S.timer then
            -- Timer 1 stops 24 frames after confirmation. Require the
            -- matching A event instead of interpreting another reset as a TID.
            if S.aKeys[#S.aKeys] == b - 24 then
                S.finish = n - 24
                S.tid = emu:read16(0x02020000)
                trim(S.presses, b - 24)
                trim(S.accepted, b - 24)
            else
                clearName()
            end
        end
    end
    S.timer = timer
end

-- Small 5x7 pixel font for builds with the optional canvas API.
local font = {
    ["S"] = {15,16,16,14,1,1,30},
    ["I"] = {14,4,4,4,4,4,14},
    ["D"] = {30,17,17,17,17,17,30},
    ["F"] = {31,16,16,30,16,16,16},
    ["+"] = {0,4,4,31,4,4,0},
    ["-"] = {0,0,0,31,0,0,0},
    ["0"] = {14,17,19,21,25,17,14},
    ["1"] = {4,12,4,4,4,4,14},
    ["2"] = {14,17,1,2,4,8,31},
    ["3"] = {30,1,1,14,1,1,30},
    ["4"] = {2,6,10,18,31,2,2},
    ["5"] = {31,16,16,30,1,1,30},
    ["6"] = {14,16,16,30,17,17,14},
    ["7"] = {31,1,2,4,8,8,8},
    ["8"] = {14,17,17,14,17,17,14},
    ["9"] = {14,17,17,15,1,1,14}
}

local function initHud()
    S.layer = canvas:newLayer(80, 59)
    S.layer:setPosition(157, 3)
    S.pen = image.newPainter(S.layer.image)
    S.pen:setStrokeWidth(0)
    S.pen:setBlend(false)
    S.pen:setFill(true)
end

local function rect(x, y, w, h, color)
    S.pen:setFillColor(color)
    S.pen:drawRectangle(x, y, w, h)
end

local function glyph(x, y, c, color)
    for row, bits in ipairs(font[c]) do
        for col = 4, 0, -1 do
            if bits % 2 == 1 then S.layer.image:setPixel(x + col, y + row - 1, color) end
            bits = math.floor(bits / 2)
        end
    end
end

local function drawLine(y, label, value, color)
    rect(0, y, 21 + #value * 6, 11, 0xE6102029)
    for i=1,#label do glyph(3+(i-1)*6, y+2, label:sub(i,i), color) end
    for i=1,#value do glyph(18+(i-1)*6, y+2, value:sub(i,i), 0xFFFFFFFF) end
end

local function drawHud()
    if not S.layer then initHud() end
    rect(0, 0, 80, 59, 0)
    if S.game and not S.hidden then
        drawLine(0, "F", tostring(S.frame), 0xFFABD9FF)
        drawLine(12, "F1", S.f1 and tostring(S.f1) or "-", 0xFF57F2C5)
        drawLine(24, "F2", S.f2 and tostring(S.f2) or "-", 0xFFFFD070)
        drawLine(36, "S", tostring(#S.accepted), 0xFFFFAB7D)
        if S.tid then drawLine(48, "ID", string.format("%05d", S.tid), 0xFF57F2C5) end
    end
    S.layer:update()
end

local function recent(list)
    if #list == 0 then return "-" end
    local first = math.max(1, #list-3)
    return (first > 1 and ".. " or "") .. table.concat(list, " ", first)
end

local function display(now)
    S.frame = now
    S.f1 = S.base and (S.entry or now) - S.base
    S.f2 = S.entry and (S.finish or now) - S.entry
    S.panel:clear()
    if not S.game then
        S.panel:print("Waiting for FR/LG JP 1.0 or FR US 1.1")
    else
        local phase = S.finish and "DONE" or S.entry and "F2" or S.base and "F1" or "WAIT"
        local text = {
            S.game.name.."    "..phase.."    F "..now,
            "F1     "..(S.f1 or "-").."     F2     "..(S.f2 or "-"),
            "TID    "..(S.tid and string.format("%05d",S.tid) or "-"),
            "",
            "Intro A      "..(S.base or "-"),
            "Name entry   "..(S.entry or "-"),
            "Confirm A    "..(S.finish or "-"),
            "",
            "SELECT OK    "..#S.accepted.." / "..#S.presses.." pressed",
            "OK at F2     "..recent(S.accepted),
            "Tap at F2    "..recent(S.presses),
            "A at F2      "..recent(S.aKeys),
            "START at F2  "..recent(S.startKeys),
            "ftbase()    ftlog()    fthud()"
        }
        S.panel:print(table.concat(text,"\n"))
    end
    if canvas and image and not S.noHud and (S.game or S.layer) then
        local ok,err=pcall(drawHud)
        if not ok then
            S.noHud=true
            console:warn("FRLG F1 F2: panel only. "..tostring(err))
        end
    end
end

function ftnow()
    if not emu then return end
    local now=emu:currentFrame()
    sync(now)
    display(now)
end
S.refresh=ftnow

function ftbase(frame)
    if not emu or not S.game then return end
    local now=emu:currentFrame()
    frame=frame or now
    if type(frame)~="number" or frame<0 or frame>now or frame%1~=0 then
        console:warn("Use ftbase() or ftbase(972) after frame 972")
        return
    end
    if S.entry and frame>S.entry then clearName() end
    S.base=frame
    ftnow()
end

function ftlog()
    console:log("F1 "..(S.f1 or "-").."  F2 "..(S.f2 or "-").."  TID "..(S.tid and string.format("%05d",S.tid) or "-"))
    console:log("SELECT taps @ F2: "..table.concat(S.presses," "))
    console:log("SELECT accepted @ F2: "..table.concat(S.accepted," "))
end

function fthud()
    S.hidden=not S.hidden
    ftnow()
end

function ftreset()
    clearRun()
    identify()
    if emu then
        S.timer=emu:read16(0x04000106)==0x80
        ftnow()
    else
        display(0)
    end
end

callbacks:add("frame",function()
    local n=emu:currentFrame()
    -- The current GBA frame ends before the counter increments.
    sync(n+1)
    sample(n)
    display(n+1)
end)
callbacks:add("reset",ftreset)
callbacks:add("start",ftreset)
ftreset()
