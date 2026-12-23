import { app, BrowserWindow, dialog, Menu, shell } from "electron";
import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import readline from "node:readline";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const READY_SIGNAL_PREFIX = "VDES_BACKEND_READY:";
const APP_DATA_DIR_NAME = "VDES-AIS-Simulator";
const STARTUP_TIMEOUT_MS = 30_000;
const SHUTDOWN_GRACE_MS = 3_000;

let mainWindow = null;
let backendProcess = null;
let backendPort = null;
let isQuitting = false;
let isRestarting = false;
const stderrTail = [];

function recordStderr(line) {
  stderrTail.push(line);
  if (stderrTail.length > 60) {
    stderrTail.shift();
  }
}

function getUserDataDir() {
  if (process.env.VDES_DATA_DIR) {
    return process.env.VDES_DATA_DIR;
  }
  if (process.platform === "darwin") {
    return path.join(os.homedir(), "Library", "Application Support", APP_DATA_DIR_NAME);
  }
  if (process.platform === "win32") {
    const appData = process.env.APPDATA || path.join(os.homedir(), "AppData", "Roaming");
    return path.join(appData, APP_DATA_DIR_NAME);
  }
  const xdg = process.env.XDG_DATA_HOME || path.join(os.homedir(), ".local", "share");
  return path.join(xdg, APP_DATA_DIR_NAME);
}

function ensureDir(dirPath) {
  fs.mkdirSync(dirPath, { recursive: true });
  return dirPath;
}

function resolveBackendCommand() {
  const exeName = process.platform === "win32" ? "vdes_backend.exe" : "vdes_backend";

  // 1. Packaged Electron resources path
  if (app.isPackaged) {
    const bundledExe = path.join(process.resourcesPath, "backend", "vdes_backend", exeName);
    if (!fs.existsSync(bundledExe)) {
      throw new Error(`未找到内置后端可执行文件: ${bundledExe}`);
    }
    return {
      command: bundledExe,
      args: ["--host", "127.0.0.1", "--port", "0", "--watch-stdin"],
      cwd: path.dirname(bundledExe),
    };
  }

  // 2. Local pre-built PyInstaller dist (for unpackaged desktop testing)
  const repoRoot = path.resolve(__dirname, "..", "..");
  const localFrozen = path.join(repoRoot, "packaging", "dist", "vdes_backend", exeName);
  if (fs.existsSync(localFrozen) && process.env.VDES_USE_DEV_PYTHON !== "1") {
    return {
      command: localFrozen,
      args: ["--host", "127.0.0.1", "--port", "0", "--watch-stdin"],
      cwd: path.dirname(localFrozen),
    };
  }

  // 3. Fallback: launch Python launcher directly via uv in dev mode
  const launcherScript = path.join(repoRoot, "backend", "launcher.py");
  return {
    command: "uv",
    args: [
      "run",
      "--directory",
      path.join(repoRoot, "backend"),
      "python",
      launcherScript,
      "--host",
      "127.0.0.1",
      "--port",
      "0",
      "--watch-stdin",
    ],
    cwd: repoRoot,
  };
}

function checkHealthOnce(port) {
  return new Promise((resolve) => {
    const req = http.get(
      {
        hostname: "127.0.0.1",
        port,
        path: "/api/health",
        timeout: 2000,
      },
      (res) => {
        let body = "";
        res.on("data", (chunk) => {
          body += chunk;
        });
        res.on("end", () => {
          if (res.statusCode === 200) {
            try {
              const parsed = JSON.parse(body);
              resolve(parsed?.status === "ok");
              return;
            } catch {
              resolve(false);
              return;
            }
          }
          resolve(false);
        });
      }
    );
    req.on("error", () => resolve(false));
    req.on("timeout", () => {
      req.destroy();
      resolve(false);
    });
  });
}

async function waitForHealth(port, timeoutMs = 15_000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (await checkHealthOnce(port)) {
      return true;
    }
    await new Promise((r) => setTimeout(r, 150));
  }
  return false;
}

function startBackendSidecar() {
  return new Promise((resolve, reject) => {
    stderrTail.length = 0;
    const { command, args, cwd } = resolveBackendCommand();

    const child = spawn(command, args, {
      cwd,
      stdio: ["pipe", "pipe", "pipe"],
      windowsHide: true,
      // On POSIX, spawn in its own process group so negative PID kill terminates all Sweep children.
      detached: process.platform !== "win32",
      env: {
        ...process.env,
        PYTHONUNBUFFERED: "1",
      },
    });

    backendProcess = child;
    let settled = false;

    const timer = setTimeout(() => {
      if (!settled) {
        settled = true;
        reject(
          new Error(
            `后端服务启动超时 (${STARTUP_TIMEOUT_MS / 1000}s)。\n最近日志:\n${stderrTail.join("\n")}`
          )
        );
      }
    }, STARTUP_TIMEOUT_MS);

    const rlOut = readline.createInterface({ input: child.stdout });
    rlOut.on("line", async (line) => {
      const trimmed = line.trim();
      if (!trimmed.startsWith(READY_SIGNAL_PREFIX) || settled) {
        return;
      }
      try {
        const payload = JSON.parse(trimmed.slice(READY_SIGNAL_PREFIX.length));
        const port = Number(payload.port);
        if (!Number.isInteger(port) || port <= 0) {
          throw new Error(`Invalid port in ready signal: ${trimmed}`);
        }
        const healthy = await waitForHealth(port, 15_000);
        if (!healthy) {
          throw new Error(`后端已监听端口 ${port}，但 /api/health 未返回就绪状态。`);
        }
        settled = true;
        clearTimeout(timer);
        backendPort = port;
        resolve(port);
      } catch (err) {
        settled = true;
        clearTimeout(timer);
        reject(err);
      }
    });

    const rlErr = readline.createInterface({ input: child.stderr });
    rlErr.on("line", (line) => {
      recordStderr(line);
    });

    child.on("error", (err) => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(new Error(`无法启动后端进程 (${command}): ${err.message}`));
      }
    });

    child.on("exit", (code, signal) => {
      if (backendProcess === child) {
        backendProcess = null;
        backendPort = null;
      }
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(
          new Error(
            `后端进程提前退出 (code=${code}, signal=${signal})。\n最近日志:\n${stderrTail.join("\n")}`
          )
        );
      } else if (!isQuitting && !isRestarting && mainWindow && !mainWindow.isDestroyed()) {
        dialog
          .showMessageBox(mainWindow, {
            type: "error",
            title: "后端仿真引擎异常退出",
            message: `本地仿真引擎意外停止 (code=${code}, signal=${signal ?? "none"})。`,
            detail: stderrTail.slice(-15).join("\n"),
            buttons: ["重启后端", "退出应用"],
            defaultId: 0,
          })
          .then(({ response }) => {
            if (response === 0) {
              restartBackendAndReload();
            } else {
              app.quit();
            }
          });
      }
    });
  });
}

function forceKillProcessTree(pid) {
  if (!pid) return;
  if (process.platform === "win32") {
    try {
      spawnSync("taskkill", ["/pid", String(pid), "/T", "/F"], {
        windowsHide: true,
        stdio: "ignore",
      });
    } catch {
      // Ignore if already exited
    }
    return;
  }
  try {
    process.kill(-pid, "SIGKILL");
  } catch {
    try {
      process.kill(pid, "SIGKILL");
    } catch {
      // Already exited
    }
  }
}

async function stopBackendSidecar() {
  const child = backendProcess;
  if (!child || child.exitCode !== null || child.signalCode !== null) {
    backendProcess = null;
    backendPort = null;
    return;
  }

  const pid = child.pid;
  const exitedPromise = new Promise((resolve) => {
    child.once("exit", () => resolve(true));
  });

  // 1. Close stdin so --watch-stdin triggers graceful Uvicorn shutdown
  try {
    child.stdin?.end();
  } catch {
    // Ignore
  }

  // 2. Send graceful termination signal to process group (POSIX) or process (Windows)
  try {
    if (process.platform !== "win32" && pid) {
      process.kill(-pid, "SIGTERM");
    } else {
      child.kill("SIGTERM");
    }
  } catch {
    // Ignore if already stopped
  }

  // 3. Wait up to SHUTDOWN_GRACE_MS, then force-kill entire process tree
  const cleanExit = await Promise.race([
    exitedPromise,
    new Promise((resolve) => setTimeout(() => resolve(false), SHUTDOWN_GRACE_MS)),
  ]);

  if (!cleanExit) {
    forceKillProcessTree(pid);
    await Promise.race([
      exitedPromise,
      new Promise((resolve) => setTimeout(() => resolve(true), 1500)),
    ]);
  }

  if (backendProcess === child) {
    backendProcess = null;
    backendPort = null;
  }
}

function attachDownloadHandler(win) {
  win.webContents.session.on("will-download", (_event, item) => {
    const exportsDir = ensureDir(path.join(getUserDataDir(), "exports"));
    const suggested = item.getFilename() || "vdes_export.dat";
    const defaultPath = path.join(exportsDir, suggested);

    const chosenPath = dialog.showSaveDialogSync(win, {
      title: "保存实验导出文件",
      defaultPath,
      buttonLabel: "保存",
    });

    if (!chosenPath) {
      item.cancel();
      return;
    }

    item.setSavePath(chosenPath);
    item.once("done", (_doneEvent, state) => {
      if (state === "completed" && !win.isDestroyed()) {
        dialog
          .showMessageBox(win, {
            type: "info",
            title: "文件导出完成",
            message: `已保存至：\n${chosenPath}`,
            buttons: ["打开所在文件夹", "确定"],
            defaultId: 1,
          })
          .then(({ response }) => {
            if (response === 0) {
              shell.showItemInFolder(chosenPath);
            }
          });
      }
    });
  });
}

async function restartBackendAndReload() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  isRestarting = true;
  try {
    await mainWindow.loadFile(path.join(__dirname, "splash.html"));
    await stopBackendSidecar();
    const port = await startBackendSidecar();
    await mainWindow.loadURL(`http://127.0.0.1:${port}/`);
  } catch (err) {
    dialog.showErrorBox("重启后端失败", err instanceof Error ? err.message : String(err));
  } finally {
    isRestarting = false;
  }
}

function buildApplicationMenu() {
  const isMac = process.platform === "darwin";
  const template = [
    ...(isMac
      ? [
          {
            label: app.name,
            submenu: [
              { role: "about", label: "关于 VDES & AIS 仿真平台" },
              { type: "separator" },
              { role: "hide", label: "隐藏" },
              { role: "hideOthers", label: "隐藏其他" },
              { role: "unhide", label: "全部显示" },
              { type: "separator" },
              { role: "quit", label: "退出" },
            ],
          },
        ]
      : []),
    {
      label: "文件",
      submenu: [
        {
          label: "打开用户数据目录",
          click: () => {
            shell.openPath(ensureDir(getUserDataDir()));
          },
        },
        {
          label: "打开自定义场景目录",
          click: () => {
            shell.openPath(ensureDir(path.join(getUserDataDir(), "scenarios", "custom")));
          },
        },
        {
          label: "打开运行日志目录",
          click: () => {
            shell.openPath(ensureDir(path.join(getUserDataDir(), "logs")));
          },
        },
        { type: "separator" },
        isMac ? { role: "close", label: "关闭窗口" } : { role: "quit", label: "退出" },
      ],
    },
    {
      label: "编辑",
      submenu: [
        { role: "undo", label: "撤销" },
        { role: "redo", label: "重做" },
        { type: "separator" },
        { role: "cut", label: "剪切" },
        { role: "copy", label: "复制" },
        { role: "paste", label: "粘贴" },
        { role: "selectAll", label: "全选" },
      ],
    },
    {
      label: "视图与工具",
      submenu: [
        { role: "reload", label: "刷新页面" },
        { role: "forceReload", label: "强制刷新" },
        {
          label: "重启本地仿真后端",
          accelerator: "CmdOrCtrl+Shift+R",
          click: () => {
            restartBackendAndReload();
          },
        },
        { type: "separator" },
        {
          label: "切换开发者工具 (DevTools)",
          accelerator: isMac ? "Alt+Command+I" : "Ctrl+Shift+I",
          click: () => {
            mainWindow?.webContents.toggleDevTools();
          },
        },
        { type: "separator" },
        { role: "resetZoom", label: "重置缩放" },
        { role: "zoomIn", label: "放大" },
        { role: "zoomOut", label: "缩小" },
        { role: "togglefullscreen", label: "切换全屏" },
      ],
    },
    {
      label: "帮助",
      submenu: [
        {
          label: "关于平台与标准基线",
          click: () => {
            const detail = [
              "规范基线：ITU-R M.2092-2 (02/2026) & ITU-R M.1371-6 (02/2026)",
              `本地后端地址：${
                process.env.VDES_DEV_URL ||
                (backendPort ? `http://127.0.0.1:${backendPort}` : "未启动")
              }`,
              `用户数据目录：${getUserDataDir()}`,
            ].join("\n");
            dialog.showMessageBox(mainWindow, {
              type: "info",
              title: "关于 VDES & AIS 通信容量仿真平台",
              message: `VDES & AIS 通信容量仿真平台 v${app.getVersion()}`,
              detail,
            });
          },
        },
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

async function createMainWindow() {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 1120,
    minHeight: 720,
    title: "VDES & AIS 通信容量仿真工作台",
    show: false,
    backgroundColor: "#0f172a",
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  attachDownloadHandler(mainWindow);

  // Open external http(s) links in system browser instead of navigating Electron shell
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith("http://") || url.startsWith("https://")) {
      shell.openExternal(url);
    }
    return { action: "deny" };
  });

  mainWindow.once("ready-to-show", () => {
    mainWindow?.show();
  });

  mainWindow.on("closed", () => {
    mainWindow = null;
  });

  // Immediately render local splash while sidecar initializes
  await mainWindow.loadFile(path.join(__dirname, "splash.html"));

  const devUrl = process.env.VDES_DEV_URL?.trim();
  if (devUrl) {
    await mainWindow.loadURL(devUrl);
    return;
  }

  try {
    const port = await startBackendSidecar();
    if (mainWindow && !mainWindow.isDestroyed()) {
      await mainWindow.loadURL(`http://127.0.0.1:${port}/`);
    }
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    dialog.showErrorBox("仿真平台启动失败", msg);
    app.quit();
  }
}

// Single-instance lock so double-clicking app icon focuses existing window
const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(async () => {
    buildApplicationMenu();
    await createMainWindow();

    app.on("activate", async () => {
      if (BrowserWindow.getAllWindows().length === 0) {
        await createMainWindow();
      }
    });
  });
}

app.on("before-quit", (event) => {
  if (isQuitting) return;
  isQuitting = true;
  if (backendProcess) {
    event.preventDefault();
    stopBackendSidecar().finally(() => {
      app.quit();
    });
  }
});

app.on("window-all-closed", () => {
  isQuitting = true;
  stopBackendSidecar().finally(() => {
    app.quit();
  });
});

for (const sig of ["SIGINT", "SIGTERM"]) {
  process.on(sig, () => {
    isQuitting = true;
    stopBackendSidecar().finally(() => {
      process.exit(0);
    });
  });
}
