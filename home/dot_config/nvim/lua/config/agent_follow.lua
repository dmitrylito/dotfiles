-- Follow files that agents edit outside this Neovim. On at startup; <leader>aF toggles. Every
-- second it finds the most recently written modified/untracked file in the git root,
-- opens it in the nearest normal window, jumps to the changed lines and flashes
-- them. It never switches files while you are in insert/visual mode or when the
-- target buffer has unsaved edits of yours.
--
-- Polling misses edits that are committed before the next tick (the chezmoi repo
-- auto-commits every Claude Edit/Write). Claude Code's nvim-follow.sh hook covers
-- those: it calls M.claude_edit("pre"/"post", path) over this Neovim's socket.
local M = {}

local INTERVAL_MS = 1000
local MAX_BYTES = 1024 * 1024
local FLASH_MS = 2000

local ns = vim.api.nvim_create_namespace("agent_follow")
local state = { timer = nil, root = nil, since = 0, busy = false, snap = {} }

local function index_lines(path)
  local rel = vim.fs.relpath(state.root, path)
  if not rel then
    return {}
  end
  local res = vim.system({ "git", "-C", state.root, "show", ":" .. rel }, { text = true }):wait()
  return res.code == 0 and vim.split(res.stdout, "\n", { plain = true }) or {}
end

local function target_win()
  local wins = { vim.api.nvim_get_current_win() }
  vim.list_extend(wins, vim.api.nvim_tabpage_list_wins(0))
  for _, win in ipairs(wins) do
    local buf = vim.api.nvim_win_get_buf(win)
    if vim.api.nvim_win_get_config(win).relative == "" and vim.bo[buf].buftype == "" then
      return win
    end
  end
end

local function first_change(old, new)
  local a = table.concat(old, "\n") .. "\n"
  local b = table.concat(new, "\n") .. "\n"
  local hunks = vim.text.diff(a, b, { result_type = "indices" })
  if not hunks or #hunks == 0 then
    return nil
  end
  local _, _, start, count = unpack(hunks[1])
  return math.max(start, 1), count
end

local function show(path)
  local mode = vim.api.nvim_get_mode().mode
  if mode:find("^[iRvVsS\22\19]") then
    return
  end
  local existing = vim.fn.bufnr(path)
  if existing ~= -1 and vim.bo[existing].modified then
    return
  end
  local win = target_win()
  if not win then
    return
  end

  local ok, new = pcall(vim.fn.readfile, path)
  if not ok then
    return
  end
  local old = state.snap[path] or index_lines(path)
  state.snap[path] = new

  vim.api.nvim_win_call(win, function()
    if existing ~= -1 then
      vim.cmd.checktime(existing)
    end
    vim.cmd.edit(vim.fn.fnameescape(path))
  end)

  local start, count = first_change(old, new)
  if not start then
    return
  end
  local buf = vim.api.nvim_win_get_buf(win)
  local last = vim.api.nvim_buf_line_count(buf)
  start = math.min(start, last)
  vim.api.nvim_win_set_cursor(win, { start, 0 })
  if count > 0 then
    local finish = math.min(start + count - 1, last)
    vim.hl.range(buf, ns, "IncSearch", { start - 1, 0 }, { finish - 1, 0 }, { regtype = "V", timeout = FLASH_MS })
  end
end

local function poll()
  if state.busy then
    return
  end
  state.busy = true
  local root = state.root
  vim.system(
    { "git", "-C", root, "ls-files", "-z", "--modified", "--others", "--exclude-standard" },
    { text = true },
    function(res)
      state.busy = false
      if res.code ~= 0 then
        return
      end
      local best, best_t
      for rel in res.stdout:gmatch("[^%z]+") do
        local st = vim.uv.fs_stat(root .. "/" .. rel)
        if st and st.type == "file" and st.size <= MAX_BYTES then
          local t = st.mtime.sec + st.mtime.nsec / 1e9
          if t > state.since and (not best_t or t > best_t) then
            best, best_t = rel, t
          end
        end
      end
      if best then
        state.since = best_t
        vim.schedule(function()
          show(root .. "/" .. best)
        end)
      end
    end
  )
end

local function start(quiet)
  state.root = vim.fs.root(0, ".git") or vim.uv.cwd()
  state.since = os.time()
  state.snap = {}
  state.timer = vim.uv.new_timer()
  state.timer:start(INTERVAL_MS, INTERVAL_MS, poll)
  if not quiet then
    vim.notify("Following agent edits in " .. vim.fn.fnamemodify(state.root, ":~"), vim.log.levels.INFO)
  end
end

local function stop()
  if state.timer then
    state.timer:stop()
    state.timer:close()
    state.timer = nil
  end
end

function M.claude_edit(phase, path)
  if not state.timer then
    return ""
  end
  if phase == "pre" then
    local ok, lines = pcall(vim.fn.readfile, path)
    state.snap[path] = ok and lines or {}
  elseif phase == "post" then
    local st = vim.uv.fs_stat(path)
    if st then
      state.since = math.max(state.since, st.mtime.sec + st.mtime.nsec / 1e9)
    end
    vim.schedule(function()
      show(path)
    end)
  end
  return ""
end

function M.enable()
  if not state.timer then
    start(true)
  end
end

function M.toggle()
  return Snacks.toggle.new({
    id = "agent_follow",
    name = "Follow Agent Edits",
    get = function()
      return state.timer ~= nil
    end,
    set = function(on)
      if on then
        start()
      else
        stop()
      end
    end,
  })
end

return M
