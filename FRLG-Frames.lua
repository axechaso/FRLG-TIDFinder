-- FRLG-Frames.lua | mGBA desktop, GBA
-- F = completed frames / zero-based index of the next input.
-- fz() sets a relative origin, fz(972) uses frame 972, fc() removes it.
-- frnow() refreshes the display while paused. No keys or game memory are changed.

if FRLGFrames and FRLGFrames.refresh then
    FRLGFrames.refresh()
    return
end

local S = { panel = console:createBuffer("FRLG Frames") }
FRLGFrames = S
S.panel:setSize(34, 7)

-- Small 5x7 pixel font for builds with the optional canvas API.
local font = {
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
    S.layer = canvas:newLayer(74, 23)
    S.layer:setPosition(3, 3)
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

local function drawNumber(y, label, n, accent)
    local digits = string.format("%06d", math.abs(n))
    rect(0, y, 14 + #digits * 6, 11, 0xE6102029)
    glyph(3, y + 2, label, accent)
    for i = 1, #digits do
        glyph(12 + (i - 1) * 6, y + 2, digits:sub(i, i), 0xFFFFFFFF)
    end
end

local function drawHud(frame, elapsed)
    if not S.layer then initHud() end
    rect(0, 0, 74, 23, 0)
    drawNumber(0, "F", frame, 0xFF57F2C5)
    if elapsed then
        drawNumber(12, elapsed < 0 and "-" or "+", elapsed, 0xFFFFD070)
    end
    S.layer:update()
end

local function display(frame)
    local elapsed = S.origin and (frame - S.origin)
    S.frame = frame
    local last = frame == 0 and "-" or tostring(frame - 1)
    local mark = S.origin and tostring(S.origin) or "-"
    local rel = elapsed and string.format("%+d", elapsed) or "-"
    S.panel:clear()
    S.panel:print(string.format(
        "FRAME     %s\nLast      %s\nOrigin    %s\nRelative  %s\n\nfz()  zero    fc()  clear\nfrnow()  refresh",
        frame, last, mark, rel))
    if canvas and image and not S.noHud then
        local ok, err = pcall(drawHud, frame, elapsed)
        if not ok then
            S.noHud = true
            console:warn("FRLG Frames: panel only. " .. tostring(err))
        end
    end
end

function frnow()
    if emu then
        display(emu:currentFrame())
    else
        S.panel:clear()
        S.panel:print("Waiting for a GBA game...")
    end
end
S.refresh = frnow

function fz(frame)
    if not emu then return end
    if frame == nil then frame = emu:currentFrame() end
    if type(frame) ~= "number" or frame < 0 or frame > 4294967295 or frame % 1 ~= 0 then
        console:warn("Use fz() or fz(972)")
        return
    end
    S.origin = frame
    frnow()
end

function fc()
    S.origin = nil
    frnow()
end

-- In this GBA core the frame callback runs before frameCounter increments.
-- Outside the callback (e.g. while paused) currentFrame already gives the
-- next input index. Always sample the core, including on rewind/load.
callbacks:add("frame", function()
    display((emu:currentFrame() + 1) % 4294967296)
end)
callbacks:add("reset", fc)
callbacks:add("start", fc)
frnow()
