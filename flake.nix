
{
  description = "Scarlett dev environment (NixOS/Nix) -- without build123d and mediapipe";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-24.11";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, flake-utils }:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = import nixpkgs { inherit system; config.allowUnfree = true; };
        py = pkgs.python312;
        pyPkgs = py.pkgs;

        pythonEnv = py.withPackages (ps: with ps; [
          fastapi
          pydantic
          uvicorn
          python-dotenv
          requests
          aiohttp
          psutil
          jeepney
          numpy
          mutagen
          zeroconf
          exceptiongroup
          chess
          google-auth
          google-auth-oauthlib
          google-api-python-client
          paho-mqtt
          python-socketio
          pillow

          pyaudio
          opencv4
          playwright
          pyautogui
          mss
        ]);

        pipOnlyRequirements = pkgs.writeText "requirements-pip-only.txt" ''
          python-vlc
          ddgs
          aiogram
          google-genai
          browser-use>=1.0,<2
          taskgroup
        '';

        nativeLibs = with pkgs; [
          stdenv.cc.cc.lib
          portaudio
          vlc
          ffmpeg
          nss
          libGL
          libglvnd
          xorg.libX11
          xorg.libXtst
          xorg.libXext
          zlib
        ];
      in
      {
        devShells.default = pkgs.mkShell {
          name = "scarlett";

          buildInputs = [
            pythonEnv
            pkgs.nodejs_20
            pkgs.git
            pkgs.ffmpeg
            pkgs.vlc
            pkgs.playwright-driver.browsers
          ] ++ nativeLibs;

          LD_LIBRARY_PATH = pkgs.lib.makeLibraryPath nativeLibs;

          PLAYWRIGHT_BROWSERS_PATH = "${pkgs.playwright-driver.browsers}";
          PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD = "1";
          ELECTRON_OVERRIDE_DIST_PATH = "${pkgs.electron}/bin";

          shellHook = ''
            export SCARLETT_ROOT="$(pwd)"
            VENV="$SCARLETT_ROOT/.nix-venv"

            if [ ! -d "$VENV" ]; then
              echo "==> creating pip venv on top of the nix python (first run only)"
              ${py}/bin/python -m venv --system-site-packages "$VENV"
            fi
            echo "${pythonEnv}/${py.sitePackages}" > "$VENV/${py.sitePackages}/nix-env.pth"
            source "$VENV/bin/activate"

            pip install --disable-pip-version-check -q -r ${pipOnlyRequirements}

            if [ ! -f backend/.env ] && [ -f backend/.env.example ]; then
              cp backend/.env.example backend/.env
              sed -i 's/^OS=.*/OS=Linux/' backend/.env
              echo "==> created backend/.env (set GEMINI_API_KEY yourself)"
            fi

            echo ""
            echo "Scarlett dev shell ready (build123d / mediapipe are NOT installed:"
            echo "  face-login (backend/authenticator.py) and the CAD plugin are disabled)."
            echo ""
            echo "Run it:"
            echo "  node_modules/.bin/vite &    # or: npm run dev"
            echo "  python backend/server.py"
          '';
        };
      });
}

