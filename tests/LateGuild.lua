-- Run with Lua 5.1 from the repository root.
-- At login the client says the player is in a guild before it knows which. Crafting and gear sync
-- bind as soon as it does: on their own within seconds, and at once when a guildmate's message
-- arrives first, which is read, not dropped as from another guild.
strmatch = string.match
local function noop() end
dofile("ZugAndTheZugs/Libs/LibStub.lua")
dofile("ZugAndTheZugs/Libs/LibSerialize.lua")
dofile("ZugAndTheZugs/Libs/LibDeflate.lua")
local codec, wire = LibStub("ZUGFeatures-LibSerialize"), LibStub("LibDeflate")

local function boot()
    local s = { now = 2000000, pending = {}, frames = {}, handlers = {}, club = nil }
    local function frame()
        local f = { events = {}, scripts = {} }
        function f.RegisterEvent(self, event)
            if event == "CLUBS_LOADED" then error('Attempt to register unknown event "CLUBS_LOADED"') end
            self.events[event] = true
        end
        function f.SetScript(self, name, fn) self.scripts[name] = fn end
        for _, m in ipairs({ "SetSize", "SetPoint", "SetAlpha", "SetUnit", "Hide", "Show" }) do f[m] = noop end
        f.GetDisplayInfo = function() return 0 end
        s.frames[#s.frames + 1] = f
        return f
    end
    local comm = {}
    function comm.RegisterComm(_, prefix, fn) s.handlers[prefix] = fn end
    function comm.SendCommMessage() end
    s.c = { name = "First Lemon" }
    local env = setmetatable({
        LibStub = function(name) if name == "AceComm-3.0" then return comm end return LibStub(name) end,
        CreateFrame = frame,
        GetServerTime = function() return s.now end, UnitFullName = function() return "First", "Lemon" end,
        IsInGuild = function() return true end, GetGuildInfo = function() return "Zug and The Zugs" end,
        GetRealmName = function() return "Forever" end, C_Club = { GetGuildClubId = function() return s.club end },
        C_AddOns = { GetAddOnMetadata = function() return "0.10.0" end },
        GetProfessions = function() return 1 end,
        GetProfessionInfo = function() return "Alchemy", nil, 150, 150, nil, nil, 171 end,
        IsPlayerSpell = function(id) return id == 2329 end,
        GetNumGuildMembers = function() return 0 end,
        GetInventoryItemLink = function(_, slot) if slot == 16 then return "|cff00ff00|Hitem:123:0|h[Sword]|h|r" end end,
        GetInventoryItemID = function() return nil end,
        UnitRace = function() return "Human", "Human", 1 end, UnitSex = function() return 2 end,
        GetMoney = function() return 100 end,
        securecallfunction = function(fn, ...) return fn(...) end,
        GetTime = function() return s.now end, date = os.date, print = noop,
        C_Timer = { NewTicker = noop, After = function(delay, fn) s.pending[#s.pending + 1] = { at = s.now + delay, fn = fn } end },
    }, { __index = _G })
    for _, file in ipairs({ "Debug", "Version", "Comm", "Repair", "Bounty", "Sync", "Crafting/Client",
        "Crafting/ProfCatalogForever", "Crafting/Professions", "Crafting/ProfDirectory", "Crafting/ProfSync",
        "Crafting/CraftOrders", "Crafting/Sync", "Crafting/Page", "MemberGear" }) do
        setfenv(assert(loadfile("ZugAndTheZugs/" .. file .. ".lua")), env)("ZugAndTheZugs", s.c)
    end
    for _, event in ipairs({ "PLAYER_LOGIN", "PLAYER_ENTERING_WORLD" }) do
        for _, f in ipairs(s.frames) do
            if f.events[event] and f.scripts.OnEvent then f.scripts.OnEvent(f, event) end
        end
    end
    -- Runs what is due in the next `seconds`.
    function s.run(seconds)
        local untilT = s.now + seconds
        while true do
            table.sort(s.pending, function(x, y) return x.at < y.at end)
            if #s.pending == 0 or s.pending[1].at > untilT then break end
            local t = table.remove(s.pending, 1)
            s.now = math.max(s.now, t.at)
            t.fn()
        end
        s.now = untilT
    end
    function s.logged(pattern)
        local n = 0
        for _, line in ipairs(s.c.DebugLog.Lines()) do if line:find(pattern) then n = n + 1 end end
        return n
    end
    return s
end

-- The guild loads three seconds after login: the retry binds it.
local a = boot()
assert(a.logged("%[Guild%]  Guild not loaded yet: crafting and gear sync wait for it") == 1)
assert(not a.c.Crafting.guild)
a.run(2)
a.club = 7
a.run(60)
assert(a.c.Crafting.guild == "7", "bound by the retry")
assert(a.logged("%[Guild%]  Crafting and gear sync bound to guild 7") == 1)
assert(a.logged("%[Craft Out%]  Professions sum") >= 1 and a.logged("%[Craft Out%]  Orders ask") >= 1)
assert(a.logged("%[Gear%]  Sharing own snapshot") >= 1, "own gear shared")
-- Once bound, the retry stops.
local before = #a.pending
a.run(60)
assert(#a.pending <= before)

-- A guildmate's message arrives before the retry: it binds, and is read.
local b = boot()
b.club = 7
local message = wire:EncodeForWoWAddonChannel(codec:Serialize({ v = 2, g = "7", d = "prof", a = "ask", p = {}, ver = "0.10.0" }))
b.handlers.ZUGSync2("ZUGSync2", message, "GUILD", "Second Lemon")
assert(b.c.Crafting.guild == "7", "bound by the message")
assert(b.logged("another guild") == 0)
assert(b.logged("%[Craft In%]  Professions ask from Second Lemon") == 1)
print("Late guild: crafting and gear sync bind within seconds of the guild loading, or at once on a guildmate's message.")
