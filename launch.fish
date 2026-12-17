#!/usr/bin/env fish
cd $HOME/Projects/Scarlett; or exit 1
source Scarlett_env/bin/activate.fish

mkdir -p logs

proxychains4 python backend/server.py >logs/backend.log 2>&1 &
set backend_pid $last_pid

function cleanup --on-event fish_exit
    kill $backend_pid 2>/dev/null
end

npm run dev >logs/frontend.log 2>&1
