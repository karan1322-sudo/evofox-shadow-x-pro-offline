EvoFox Shadow X Pro — 100% Offline WebHID Configurator
======================================================

First extract suite.zip file

This package contains the exact official EvoFox Shadow X Pro web software
patched to run 100% locally with zero internet dependency and instant loading.

Windows 11:
  - Double-click Start_App_Window.bat  (opens like a standalone desktop app)
  - OR double-click Start_ShadowXPro.bat  (opens in a Chrome/Edge tab)

Ubuntu / Linux:
  - Run ./start.sh  (browser tab) or ./start.sh --app  (standalone app window)
  - Note: On Linux, if WebHID does not detect the mouse without root, add a
    udev rule for your mouse's HIDRAW device or launch Chrome with HID access.

Important:
  - Always use Chrome, Edge, or Brave (Firefox/Safari do not support WebHID).
  - Always open via http://localhost:8080 (never double-click index.html).
  - Keep the small terminal window open while changing settings; close it or
    press Ctrl+C when finished.
