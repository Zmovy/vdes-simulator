"use strict";

const { contextBridge } = require("electron");

contextBridge.exposeInMainWorld("vdesDesktop", {
  isDesktop: true,
  platform: process.platform,
});
