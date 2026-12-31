/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/*
 * TyTon's settings for the engine.
 *
 * The engine's own defaults suit a program that never shows strangers' web pages. Firefox
 * makes them safe and complete in browser/app/profile/firefox.js, which TyTon doesn't load.
 * So the parts marked "as in Firefox" have to be compared with that file at every update.
 */

// ---- The window ----

pref("toolkit.defaultChromeURI", "chrome://tyton/content/browser.xhtml");
pref("toolkit.defaultChromeFeatures", "chrome,dialog=no,all,resizable");
pref("toolkit.winRegisterApplicationRestart", true);
pref("ui.key.menuAccessKeyFocuses", false);

// ---- Safety, as in Firefox ----

pref("security.sandbox.content.level", 9);
pref("security.allow_parent_unrestricted_js_loads", false);
pref("security.mixed_content.block_active_content", true);
pref("security.certerrors.permanentOverride", true);
pref("security.certerrors.mitm.auto_enable_enterprise_roots", true);
pref("security.certerrors.felt-privacy-v1", true);
// The engine's error pages come without Firefox's mascot, and link to Mozilla's explanations.
pref("browser.netError.illustration.enabled", false);
pref("app.support.baseURL", "https://support.mozilla.org/1/firefox/%PLATFORMVERSION%/%OS%/%LOCALE%/");
pref("network.cookie.cookieBehavior", 5);
pref("network.cookie.cookieBehavior.pbmode", 5);
pref("privacy.authPromptSpoofingProtection", true);
pref("dom.disable_open_during_load", true);
pref("dom.disable_window_flip", true);
pref("network.protocol-handler.expose-all", true);
pref("network.protocol-handler.expose.mailto", false);
pref("network.protocol-handler.expose.news", false);
pref("network.protocol-handler.expose.snews", false);
pref("network.protocol-handler.expose.nntp", false);
pref("permissions.default.camera", 0);
pref("permissions.default.microphone", 0);
pref("permissions.default.geo", 0);
pref("permissions.default.desktop-notification", 0);
pref("permissions.default.shortcuts", 0);

// ---- Ads, trackers and harmful websites ----

// The ad blocker, a Rust part of the engine (tyton/shield), has its own lists for all of these.
// Mozilla's lists of trackers and Google's of harmful websites (which need a key from Google)
// stay off, so nothing asks for them, keeps them in memory or looks every address up a second
// time.
pref("urlclassifier.enabled_mode", 0);
pref("privacy.trackingprotection.annotate_channels", false);
pref("privacy.trackingprotection.pbmode.enabled", false);
pref("privacy.trackingprotection.emailtracking.pbmode.enabled", false);
pref("privacy.trackingprotection.emailtracking.data_collection.enabled", false);
pref("privacy.trackingprotection.consentmanager.annotate_channels", false);
pref("privacy.trackingprotection.antifraud.annotate_channels", false);
pref("privacy.purge_trackers.enabled", false);
pref("browser.safebrowsing.malware.enabled", false);
pref("browser.safebrowsing.phishing.enabled", false);
pref("browser.safebrowsing.blockedURIs.enabled", false);
pref("browser.safebrowsing.downloads.enabled", false);
// Pages learn that a frame of theirs was blocked, so that its empty box can be hidden.
pref("privacy.trackingprotection.testing.report_blocked_node", true);

// ---- Behaviour, as in Firefox ----

// Links open tabs. Only pop-ups with a size of their own get a window.
pref("browser.link.open_newwindow", 3);
pref("browser.link.open_newwindow.override.external", -1);
pref("browser.link.open_newwindow.restriction", 2);
pref("browser.link.open_newwindow.disabled_in_fullscreen", false);

// Downloads go to the downloads folder without a question.
pref("browser.download.useDownloadDir", true);
pref("browser.download.folderList", 1);
pref("browser.download.manager.addToRecentDocs", true);
pref("browser.helperApps.deleteTempFileOnExit", true);

// PDFs open here, also those that a website calls just a file. Those it sends as a download are
// only saved.
pref("pdfjs.handleOctetStream", true);
pref("browser.download.force_save_internally_handled_attachments", true);

pref("general.autoScroll", true);
pref("browser.sessionhistory.max_entries", 50);
// Pages that the user left stay in memory for a while, so that going back to them is instant. A
// big one takes 300 MB, so not more than two in all tabs together, and for two or three minutes.
pref("browser.sessionhistory.max_total_viewers", 2);
pref("browser.sessionhistory.contentViewerTimeout", 120);
pref("browser.zoom.full", true);
// One empty process waits for the next page. The engine has three. And only while the user may be
// about to open one: until so many seconds after the last sign of it (SpareProcess.sys.mjs).
pref("dom.ipc.processPrelaunch.enabled", true);
pref("dom.ipc.processPrelaunch.fission.number", 1);
pref("tyton.spare_process.stay", 30);
pref("dom.ipc.processPriorityManager.backgroundUsesEcoQoS", true);
pref("accessibility.typeaheadfind", false);
pref("accessibility.typeaheadfind.timeout", 5000);
pref("accessibility.typeaheadfind.linksonly", false);
pref("accessibility.typeaheadfind.flashBar", 1);

// ---- Video ----

// The graphics card decodes VP9 and AV1, as YouTube sends them. Mozilla has this in every
// Windows version but turns it on only in its test versions.
pref("media.ffvpx-hw.enabled", true);
// Of what a video already showed, the last 30 MB stay in memory for going back: about a minute in
// Full HD. The engine alone would keep up to 150 MB.
pref("media.mediasource.eviction_threshold.shown", 31457280);
// Videos start by themselves, with sound.
pref("media.autoplay.default", 0);
// A video in a small window of its own: from the menu, with Ctrl+Shift+], or the button on the video.
pref("media.videocontrols.picture-in-picture.enabled", true);
pref("media.videocontrols.picture-in-picture.video-toggle.enabled", true);
pref("media.videocontrols.picture-in-picture.video-toggle.visibility-threshold", "1.0");
pref("media.videocontrols.picture-in-picture.audio-toggle.enabled", true);
pref("media.videocontrols.picture-in-picture.keyboard-controls.enabled", true);
pref("media.videocontrols.picture-in-picture.playback-speed.enabled", true);
pref("media.videocontrols.picture-in-picture.urlbar-button.enabled", false);
pref("media.videocontrols.picture-in-picture.enable-when-switching-tabs.enabled", false);
pref("media.videocontrols.picture-in-picture.enable-when-occluded.enabled", false);
pref("media.videocontrols.picture-in-picture.auto-close.enabled", true);
pref("media.videocontrols.picture-in-picture.auto-close.timeoutMs", 1000);

// Protected video and music. Google's module is downloaded when a page first asks for it.
pref("media.gmp-provider.enabled", true);
// As the engine has it, but with the engine's version. Mozilla's server has nothing for TyTon's.
pref("media.gmp-manager.url", "https://aus5.mozilla.org/update/3/GMP/%PLATFORM_VERSION%/%BUILD_ID%/%BUILD_TARGET%/%LOCALE%/%CHANNEL%/%OS_VERSION%/%DISTRIBUTION%/%DISTRIBUTION_VERSION%/update.xml");
pref("media.gmp-manager.chromium-update-url", "https://update.googleapis.com/service/update2/crx?response=redirect&x=id%3D%GUID%%26uc&acceptformat=crx3&updaterversion=999");
pref("media.gmp-widevinecdm.visible", true);
pref("media.gmp-widevinecdm.enabled", true);
pref("media.gmp-widevinecdm.chromium-guid", "oimompecagnajdejgnnjijobebaeigek");
pref("media.gmp-widevinecdm.allow-chromium-update", true);
pref("media.gmp-widevinecdm.force-chromium-update", false);
pref("media.gmp-widevinecdm.force-chromium-beta", false);
pref("media.gmp-gmpopenh264.visible", true);
pref("media.gmp-gmpopenh264.enabled", true);

// ---- Sleeping tabs (Sleep.sys.mjs) ----

// Minutes until a tab that nobody looks at gives its memory back, and seconds between two looks.
pref("tyton.session.save_after", 10000);
pref("tyton.sleep.after", 60);
pref("tyton.sleep.look_every", 300);
pref("tyton.sleep.tidy_after", 15);
// The window and the page in sight tidy up when nobody has touched them for a moment, as the
// engine's own test versions do. Otherwise it's five minutes.
pref("javascript.options.compact_on_user_inactive_delay", 15000);

// ---- VPN tabs (Vpn.sys.mjs) ----

// The program that connects them (vpn/ in TyTon's source), as a file of one of TyTon's releases.
pref("tyton.vpn.program", '{"address": "https://github.com/TyTonTech/tyton-browser/releases/download/v0.5.4/tyton-vpn.exe", "sha256": "415f24cc8642cc10d1b0b13ee447b3181742ecc47efb59ab0cefdf7cf13da279"}');
// Seconds that connecting may take without any progress, and that it stays after the last tab.
pref("tyton.vpn.patience", 90);
pref("tyton.vpn.stay", 60);

// ---- Other memory ----

// Keys for connecting to a server again without the whole greeting. Each connection uses one up.
// The engine alone would keep ten for each server and 8 MB in all.
pref("network.ssl_tokens_cache_records_per_entry", 4);
pref("network.ssl_tokens_cache_capacity", 3072);

// ---- Nothing is reported to anyone, and nothing runs that TyTon doesn't use ----

pref("datareporting.healthreport.uploadEnabled", false);
pref("datareporting.policy.dataSubmissionEnabled", false);
pref("toolkit.telemetry.unified", false);
pref("toolkit.telemetry.archive.enabled", false);
pref("telemetry.fog.init_on_shutdown", false);
pref("browser.dom.window.dump.enabled", false);
pref("devtools.console.stdout.chrome", false);
pref("places.loglevel", "Error");
pref("toolkit.rust-components.logging.internal-level", "Warn");
pref("browser.region.update.enabled", false);
pref("browser.region.network.url", "");
pref("network.captive-portal-service.enabled", false);
pref("network.connectivity-service.enabled", false);
pref("security.certerrors.mitm.priming.enabled", false);
pref("extensions.getAddons.cache.enabled", false);
pref("extensions.enabledScopes", 0);
pref("browser.translations.enable", false);
pref("browser.ml.enable", false);
pref("pdfjs.enableGuessAltText", false);
pref("pdfjs.enableAltTextModelDownload", false);
pref("pdfjs.enableNewBadge", false);
pref("pdfjs.featuresNotificationDismissed", true);
pref("captchadetection.actor.enabled", false);
pref("browser.pagethumbnails.capturing_disabled", true);
