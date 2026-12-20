{
  lib,
  stdenv,
  python312,
  buildNpmPackage,
  makeWrapper,
  electron,
  portaudio,
  libvlc,
  vlc,
  ffmpeg,
  nss,
  tesseract,
  playerctl,
  libpulseaudio,
  proxychains-ng,
  xdg-utils,
  makeDesktopItem,
  copyDesktopItems,
}:

let
  pname = "scarlett";
  version = "0.1.0";
  src = lib.cleanSource ../.;

  pythonEnv = python312.withPackages (
    ps: with ps; [
      pillow
      fastapi
      mss
      mutagen
      opencv4
      playwright
      psutil
      pyaudio
      pyautogui
      pydantic
      python-dotenv
      python-socketio
      uvicorn
      zeroconf
      aiohttp
      chess
      google-auth
      google-auth-oauthlib
      google-api-python-client
      numpy
      requests
      python-vlc
    ]
    ++ lib.optional (ps ? mediapipe) ps.mediapipe
  );

  frontend = buildNpmPackage {
    pname = "${pname}-frontend";
    inherit version src;

    npmDepsHash = "sha256-pLsHg609WhAUseRm83VNP7aQdzjO2tjgfyO9qthrpTA=";
    makeCacheWritable = true;
    dontNpmBuild = true;

    env = {
      ELECTRON_SKIP_BINARY_DOWNLOAD = "1";
    };

    installPhase = ''
      runHook preInstall
      mkdir -p $out/share/scarlett
      cp -r . $out/share/scarlett/
      runHook postInstall
    '';
  };

  desktopItem = makeDesktopItem {
    name = "scarlett";
    desktopName = "Scarlett";
    comment = "Scarlett AI assistant";
    exec = "scarlett";
    icon = "scarlett";
    categories = [
      "Utility"
      "Development"
    ];
    terminal = false;
  };

  runtimeLibs = [
    portaudio
    libvlc
    vlc
    nss
    libpulseaudio
    stdenv.cc.cc.lib
  ];
in
stdenv.mkDerivation {
  inherit pname version src;

  nativeBuildInputs = [
    makeWrapper
    copyDesktopItems
  ];
  buildInputs = runtimeLibs;

  desktopItems = [ desktopItem ];

  installPhase = ''
    runHook preInstall

    mkdir -p $out/share/scarlett $out/bin
    cp -r backend $out/share/scarlett/
    [ -d assets ] && cp -r assets $out/share/scarlett/

    makeWrapper ${pythonEnv}/bin/python $out/bin/scarlett-backend \
      --add-flags "$out/share/scarlett/backend/server.py" \
      --prefix LD_LIBRARY_PATH : "${lib.makeLibraryPath runtimeLibs}" \
      --prefix PATH : "${
        lib.makeBinPath [
          ffmpeg
          tesseract
          playerctl
          proxychains-ng
          xdg-utils
        ]
      }"

    makeWrapper ${electron}/bin/electron $out/bin/scarlett \
      --add-flags "${frontend}/share/scarlett" \
      --set ELECTRON_IS_DEV "1"

    mkdir -p $out/share/icons/hicolor/256x256/apps
    if [ -f assets/logo.png ]; then
      cp assets/logo.png $out/share/icons/hicolor/256x256/apps/scarlett.png
    fi

    runHook postInstall
  '';

  meta = {
    description = "Scarlett AI assistant";
    license = lib.licenses.mit;
    mainProgram = "scarlett";
    platforms = [ "x86_64-linux" ];
  };
}
