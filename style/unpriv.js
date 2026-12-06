// Copyright (C) 2008-2026 Alexander Chernov <cher@ejudge.ru>
// Modified by Artem Mirijanyan.

// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.
//
// This program is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU General Public License for more details.

var clockTimer = null;
var pingTimer = null;

/* if we have compiling/running runs and want to check status update */
var need_reload_check = 0;
/* number of retry to relax */
var reload_check_count = 0;

function setStatusString(string, default_string)
{
  if (string == null) {
    string = default_string;
  }

  loc = document.getElementById("statusString");
  if (loc != null) {
    if (loc.childNodes.length == 1) {
      loc.removeChild(loc.childNodes[0]);
    }
    loc.appendChild(document.createTextNode("/ " + string));
    loc.style.visibility = "visible";            
  }
}

function hideStatusString()
{
  loc = document.getElementById("statusString");
  if (loc != null) {
    if (loc.childNodes.length == 1) {
      loc.removeChild(loc.childNodes[0]);
    }
    loc.style.visibility = "hidden";
  }
}

// handle errors within AJAX communications
function handleError(type, errObj)
{ 
  if (pingTimer != null) {
    pingTimer = window.clearInterval(pingTimer);
    pingTimer = null;
  }

  setStatusString(updateFailedMessage, "STATUS UPDATE FAILED!");

  loc = document.getElementById("statusLine");
  if (loc != null) {
    loc.className = "server_status_error";
  }
  loc = document.getElementById("reloadButton");
  if (loc != null) {
    loc.style.visibility = "visible";
  }
}

//pretty printer
function printTime()
{
  var placeToAdd = document.getElementById("currentTime");

  if(placeToAdd.childNodes.length == 1)
    placeToAdd.removeChild(placeToAdd.childNodes[0]);

  var localTime = document.createTextNode((jsonState.h < 10 ? "0" : "") + jsonState.h + ":" + (jsonState.m < 10 ? "0" : "") + jsonState.m + ":" + (jsonState.s < 10 ? "0" : "") + jsonState.s);
  placeToAdd.appendChild(localTime);

  if (jsonState.r != null) {
    placeToAdd = document.getElementById("remainingTime");
    if (placeToAdd.childNodes.length == 1)
      placeToAdd.removeChild(placeToAdd.childNodes[0]);

    var hh = jsonState.r;
    var ss = hh % 60;
    if (ss < 10) ss = "0" + ss;
    hh = (hh - ss) / 60;
    var mm = hh % 60;
    if (mm < 10) mm = "0" + mm;
    hh = (hh - mm) / 60;
    localTime = document.createTextNode(hh + ":" + mm + ":" + ss);
    placeToAdd.appendChild(localTime);
  }
}

//updates local time for 1 second
function updateLocalTime()
{
  if (jsonState.r != null) {
    jsonState.r--;
    if (jsonState.r < 0) {
      jsonState.r = null;
      document.location.href = script_name + "?SID=" + SID + "&action=" + NEW_SRV_ACTION_VIEW_PROBLEM_SUMMARY;
    }
  }

  jsonState.s++;
  if (jsonState.s >= 60) {
    jsonState.s -= 60;
    jsonState.m++;
    if (jsonState.m >= 60) {
      jsonState.m -= 60;
      jsonState.h++;
      if (jsonState.h >= 24) {
        jsonState.h -= 24;
      }
    }
  }
  printTime();
}

function reloadPage()
{
  window.location.reload();
}

function updateTime()
{
  clearInterval(pingTimer);
  var parameters = {
      "SID": SID,
      "action": NEW_SRV_ACTION_JSON_USER_STATE,
      "x": need_reload_check
  };
  if (browserNotificationsEnabled && Notification.permission == "granted") {
    parameters.notify = 1;
    parameters.clar_cursor = browserNotificationCursor;
  }
  jQuery.ajax({
      url : script_name,
      data : parameters,
      dataType : "json",
      success : function (data) {
          jsonState = data;
          updateBrowserNotifications(data);
          printTime();
          if (jsonState.z != null) {
              setStatusString(testingCompleted, "TESTING COMPLETED");
              loc = document.getElementById("reloadButton");
              if (loc != null) {
                  loc.style.visibility = "visible";
              }
              loc = document.getElementById("statusLine");
              if (loc != null) {
                  loc.className = "server_status_alarm";
              }
              pingTimer = window.setInterval(updateTime, 60000);
          } else if (jsonState.x != null) {
              if (need_reload_check == 0) need_reload_check = 1;
              if (need_reload_check == 2) {
                  pingTimer = window.setInterval(updateTime, 60000);
              } else if (++reload_check_count > 24) {
                  // give up on a bad job...
                  need_reload_check = 2;
                  reload_check_count = 0;
                  loc = document.getElementById("reloadButton");
                  if (loc != null) {
                      loc.style.visibility = "visible";
                  }
                  setStatusString(waitingTooLong, "REFRESH PAGE MANUALLY!");
                  pingTimer = window.setInterval(updateTime, 60000);
              } else {
                  setStatusString(testingInProgressMessage, "TESTING IN PROGRESS...");
                  pingTimer = window.setInterval(updateTime, 5000);
              }
          } else {
              need_reload_check = 0;
              reload_check_count = 0;
              hideStatusString();
              pingTimer = window.setInterval(updateTime, 60000);
          }
      }});
}

function startClock()
{
  clockTimer = window.setInterval(updateLocalTime, 1000);
  if (jsonState.x != null) {
    pingTimer = window.setInterval(updateTime, 5000);
    need_reload_check = 1;
    reload_check_count = 0;
    setStatusString(testingInProgressMessage, "TESTING IN PROGRESS...");
  } else {
    pingTimer = window.setInterval(updateTime, 60000);
  }
}

function submitStatus(type, data, evt)
{
}

function submitAnswer(action, probId, answer, next_action, nextProbId)
{
    jQuery.ajax({
      url: script_name,
      data: {
          "SID": SID,
          "action": action,
          "prob_id": probId,
          "json": 1,
          "file": answer
      },
      dataType: "json",
      error: function(jqxhr, textStatus, errorThrown) {
          alert("Request failed: " + textStatus);
      },
      success: function(data) {
          if (data.status < 0) {
              alert("Operation failed: " + data.text);
          } else {
              if (nextProbId != null) {
                  document.location.href = self_url + "?SID=" + SID + "&action=" + next_action + "&prob_id=" + nextProbId;
              }
          }
      }
  });
}

function displayProblemSubmitForm(action, probId)
{
  document.location.href = script_name + "?SID=" + SID + "&action=" + action + "&prob_id=" + probId;
}

var localDraftPrefix = null;
var localDraftEnabled = false;
var localDraftEditors = [];
var localDraftStorage = null;

function removeLocalDrafts(prefix, storage)
{
  storage = storage || localDraftStorage;
  for (var i = storage.length - 1; i >= 0; --i) {
    var key = storage.key(i);
    if (key && key.indexOf(prefix) == 0) storage.removeItem(key);
  }
}

function setLocalDraftEnabled(enabled)
{
  localDraftEnabled = enabled;
  try {
    if (enabled) {
      localDraftStorage.setItem(localDraftPrefix + "enabled", "1");
    } else {
      removeLocalDrafts(localDraftPrefix, sessionStorage);
      removeLocalDrafts(localDraftPrefix, localStorage);
    }
  } catch (error) {
    localDraftEnabled = false;
  }
  localDraftEditors.forEach(function(editor) {
    editor.status.textContent = "";
    editor.controls.hidden = true;
    if (localDraftEnabled) editor.save();
  });
}

function clearLocalDrafts()
{
  setLocalDraftEnabled(false);
  try {
    localStorage.setItem("ejudge-draft-logout", localDraftPrefix + "logout:" + String(Date.now()) + ":" + String(Math.random()));
    localStorage.removeItem("ejudge-draft-logout");
  } catch (error) {
    // Drafts in this tab are already disabled if cross-tab storage is unavailable.
  }
}

function initLocalDraftEditor(textarea)
{
  var language = textarea.form.elements.lang_id;
  var problem = textarea.getAttribute("data-ejudge-draft");
  var problemKey = localDraftPrefix + draftContestId + ":" + problem + ":";
  var purpose = textarea.form.id == "ej-run-input-form" ? "test:" : "";
  var languageKey = problemKey + purpose + "language";
  if (localDraftEnabled && !textarea.value && language && language.type != "hidden") {
    var savedLanguage = localDraftStorage.getItem(languageKey);
    if (savedLanguage != null) {
      for (var i = 0; i < language.options.length; ++i) {
        if (language.options[i].value == savedLanguage && !language.options[i].disabled) language.value = savedLanguage;
      }
    }
  }
  var base = problemKey + purpose + textarea.name + ":";
  var key = base + (language ? language.value : "0");
  var timer = null;
  var controls = document.createElement("div");
  controls.className = "ej-draft-controls";
  controls.hidden = true;
  var status = document.createElement("span");
  status.setAttribute("role", "status");
  controls.appendChild(status);
  textarea.parentNode.insertBefore(controls, textarea.nextSibling);

  function save()
  {
    if (timer != null) {
      window.clearTimeout(timer);
      timer = null;
    }
    if (!localDraftEnabled) return;
    try {
      if (language) localDraftStorage.setItem(languageKey, language.value);
      if (textarea.value) localDraftStorage.setItem(key, textarea.value);
      else localDraftStorage.removeItem(key);
      controls.hidden = true;
      status.textContent = "";
    } catch (error) {
      controls.hidden = false;
      status.textContent = failedDraftMessage;
    }
  }

  function restore()
  {
    if (!localDraftEnabled) return;
    try {
      var value = localDraftStorage.getItem(key);
      // Older drafts kept the custom input under its unique field name.
      // The former shared source key remains with the ordinary submit form.
      if (value == null && purpose && textarea.name == "text_form_input") {
        var oldKey = problemKey + textarea.name + ":" + (language ? language.value : "0");
        value = localDraftStorage.getItem(oldKey);
        if (value != null) {
          localDraftStorage.setItem(key, value);
          localDraftStorage.removeItem(oldKey);
        }
      }
      if (value != null) textarea.value = value;
    } catch (error) {
      controls.hidden = false;
      status.textContent = failedDraftMessage;
    }
  }

  localDraftEditors.push({ status: status, controls: controls, save: save });
  textarea.addEventListener("input", function() {
    if (timer != null) window.clearTimeout(timer);
    timer = window.setTimeout(save, 500);
  });
  if (language && language.type != "hidden") {
    language.addEventListener("change", function() {
      if (!localDraftEnabled) {
        key = base + language.value;
        return;
      }
      save();
      key = base + language.value;
      textarea.value = "";
      restore();
    });
  }
  textarea.form.addEventListener("submit", save);
  window.addEventListener("pagehide", save);
  document.addEventListener("visibilitychange", function() {
    if (document.visibilityState == "hidden") save();
  });
  // A server-provided answer always takes precedence over a stored draft.
  if (!textarea.value) restore();
}

function initLocalDrafts()
{
  if (typeof draftUserId == "undefined" || draftUserId <= 0) return;
  var prefix = "ejudge-draft-v1:" + encodeURIComponent(script_name) + ":";
  localDraftPrefix = prefix + draftUserId + ":";
  try {
    // Remove data left in this tab by a different account on a shared computer.
    [sessionStorage, localStorage].forEach(function(storage) {
      for (var i = storage.length - 1; i >= 0; --i) {
        var key = storage.key(i);
        if (key && key.indexOf(prefix) == 0 && key.indexOf(localDraftPrefix) != 0) storage.removeItem(key);
      }
    });
    localDraftStorage = sessionStorage;
    try {
      var probe = localDraftPrefix + "storage-test";
      localStorage.setItem(probe, "1");
      localStorage.removeItem(probe);
      // Preserve drafts made by the previous, tab-local version.
      for (var i = 0; i < sessionStorage.length; ++i) {
        var key = sessionStorage.key(i);
        if (key && key.indexOf(localDraftPrefix) == 0 && localStorage.getItem(key) == null) {
          localStorage.setItem(key, sessionStorage.getItem(key));
        }
      }
      localDraftStorage = localStorage;
      removeLocalDrafts(localDraftPrefix, sessionStorage);
    } catch (error) {
      // A browser may permit tab-local storage but reject persistent writes.
    }
    localDraftEnabled = true;
    localDraftStorage.setItem(localDraftPrefix + "enabled", "1");
    document.querySelectorAll("textarea[data-ejudge-draft]").forEach(initLocalDraftEditor);
  } catch (error) {
    // Browser storage may be disabled; submission must continue to work.
  }
  var logout = document.querySelector("#ej-logout a");
  if (logout) {
    logout.addEventListener("click", clearLocalDrafts);
    logout.addEventListener("auxclick", clearLocalDrafts);
  }
  window.addEventListener("storage", function(event) {
    if (event.key == "ejudge-draft-logout" && event.newValue != null
        && event.newValue.indexOf(localDraftPrefix + "logout:") == 0) setLocalDraftEnabled(false);
  });
}

function initCodeTransfer()
{
  var normal = document.querySelector("#ej-main-submit-tab textarea[name=text_form]");
  var custom = document.querySelector("#ej-run-input-form textarea[name=text_form]");
  if (!normal || !custom) return;
  [[normal, custom, testCodeMessage, 1], [custom, normal, submitCodeMessage, 0]].forEach(function(pair) {
    var source = pair[0], target = pair[1];
    var button = document.createElement("button");
    button.type = "button";
    button.className = "ej-transfer-code";
    button.textContent = pair[2];
    source.parentNode.appendChild(button);
    function update() {
      var language = source.form.elements.lang_id.value;
      var targetLanguage = target.form.elements.lang_id;
      var allowed = targetLanguage.type == "hidden" ? targetLanguage.value == language
        : Array.from(targetLanguage.options).some(function(option) { return option.value == language && !option.disabled; });
      button.disabled = !source.value || !language || !allowed;
    }
    source.addEventListener("input", update);
    source.form.elements.lang_id.addEventListener("change", update);
    button.addEventListener("click", function() {
      var file = target.form.elements.file;
      var stored = "";
      try {
        if (localDraftEnabled) {
          var purpose = target.form.id == "ej-run-input-form" ? "test:" : "";
          var key = localDraftPrefix + draftContestId + ":" + target.getAttribute("data-ejudge-draft")
            + ":" + purpose + target.name + ":" + source.form.elements.lang_id.value;
          stored = localDraftStorage.getItem(key) || "";
        }
      } catch (error) { /* Code transfer also works without browser storage. */ }
      if (((target.value && target.value != source.value) || (stored && stored != source.value)
          || (file && file.files.length)) && !window.confirm(replaceCodeMessage)) return;
      var language = target.form.elements.lang_id;
      language.value = source.form.elements.lang_id.value;
      language.dispatchEvent(new Event("change"));
      if (file) file.value = "";
      target.value = source.value;
      target.dispatchEvent(new Event("input"));
      if (source.form.elements.eoln_type && target.form.elements.eoln_type) target.form.elements.eoln_type.value = source.form.elements.eoln_type.value;
      if ($("#ej-submit-tabs").length) $("#ej-submit-tabs").tabs("option", "active", pair[3]);
      target.focus();
    });
    update();
  });
}

function initLocalShortcuts()
{
  if (typeof script_name == "undefined") return;
  var enabled = false;
  var key = "ejudge-navigation-shortcuts-v1:" + encodeURIComponent(script_name);
  var checkbox = document.getElementById("ej-shortcuts");
  try {
    enabled = localStorage.getItem(key) == "1";
  } catch (error) {
    // A preference is optional if browser storage is unavailable.
  }
  if (checkbox) {
    checkbox.checked = enabled;
    checkbox.addEventListener("change", function() {
      enabled = checkbox.checked;
      try {
        if (enabled) localStorage.setItem(key, "1");
        else localStorage.removeItem(key);
      } catch (error) {
        // The preference still applies until this page is closed.
      }
    });
  }
  document.addEventListener("keydown", function(event) {
    if (!enabled || event.defaultPrevented || event.repeat || event.isComposing
        || !event.altKey || !event.shiftKey || event.ctrlKey || event.metaKey) return;
    var target = event.target;
    if (target && (target.isContentEditable
        || (target.closest && target.closest("input, textarea, select, button, [contenteditable], [role=textbox]")))) return;
    var links = {
      Digit1: "ej-nav-info",
      Digit2: "ej-nav-summary",
      Digit3: "ej-nav-submissions"
    };
    if (!links[event.code]) return;
    var link = document.querySelector("#" + links[event.code] + " a");
    if (!link || !link.getClientRects().length || link.target) return;
    event.preventDefault();
    link.click();
  });
}

var browserNotificationsEnabled = false;
var browserNotificationCursor = -1;
var browserNotificationKey = null;
var browserTestingNotified = false;
var browserActiveNotifications = [];

function showBrowserNotification(message, kind, action)
{
  if (!browserNotificationsEnabled || Notification.permission != "granted" || !document.hidden) return;
  try {
    var notification = new Notification("Ejudge", {
      body: message,
      tag: browserNotificationKey + ":" + kind,
      silent: true
    });
    browserActiveNotifications.push(notification);
    notification.onclick = function() {
      notification.close();
      window.focus();
      document.location.href = script_name + "?SID=" + SID + "&action=" + action;
    };
    window.setTimeout(function() {
      notification.close();
      var index = browserActiveNotifications.indexOf(notification);
      if (index >= 0) browserActiveNotifications.splice(index, 1);
    }, 20000);
  } catch (error) {
    // Permission and OS support can change while a page is open.
  }
}

function updateBrowserNotifications(data)
{
  if (!browserNotificationsEnabled || Notification.permission != "granted") return;
  if (data.x != null) browserTestingNotified = false;
  if (data.z != null && !browserTestingNotified) {
    browserTestingNotified = true;
    showBrowserNotification(testingCompleted, "testing", NEW_SRV_ACTION_VIEW_SUBMISSIONS);
  }
  var state = data.notifications;
  if (!state || !Number.isSafeInteger(state.cursor) || state.cursor < 0) return;
  if (browserNotificationCursor >= 0) {
    if (state.messages > 0) showBrowserNotification(juryReplyNotification, "reply", NEW_SRV_ACTION_VIEW_CLARS);
    if (state.announcements > 0) showBrowserNotification(announcementNotification, "announcement", NEW_SRV_ACTION_VIEW_CLARS);
  }
  browserNotificationCursor = state.cursor;
  try {
    sessionStorage.setItem(browserNotificationKey + ":cursor", String(state.cursor));
  } catch (error) {
    // The cursor still applies until this page is closed.
  }
}

function initBrowserNotifications()
{
  if (typeof draftUserId == "undefined" || draftUserId <= 0) return;
  browserNotificationKey = "ejudge-notifications-v1:" + encodeURIComponent(script_name)
    + ":" + draftUserId + ":" + draftContestId;
  var checkbox = document.getElementById("ej-notifications");
  var status = document.getElementById("ej-notification-status");
  if (!("Notification" in window) || !window.isSecureContext) {
    if (checkbox) checkbox.disabled = true;
    if (status) status.textContent = unavailableNotificationMessage;
    return;
  }
  try {
    browserNotificationsEnabled = localStorage.getItem(browserNotificationKey) == "1" && Notification.permission == "granted";
    var cursor = sessionStorage.getItem(browserNotificationKey + ":cursor");
    if (cursor != null && /^\d+$/.test(cursor) && Number.isSafeInteger(Number(cursor))) browserNotificationCursor = Number(cursor);
  } catch (error) {
    // Browser preferences are optional.
  }
  if (checkbox) {
    var permissionRequest = 0;
    checkbox.checked = browserNotificationsEnabled;
    checkbox.addEventListener("change", function() {
      var requestId = ++permissionRequest;
      if (!checkbox.checked) {
        browserNotificationsEnabled = false;
        browserActiveNotifications.forEach(function(notification) { notification.close(); });
        browserActiveNotifications = [];
        try {
          localStorage.removeItem(browserNotificationKey);
          sessionStorage.removeItem(browserNotificationKey + ":cursor");
        } catch (error) { /* Disabled storage must not affect other settings. */ }
        browserNotificationCursor = -1;
        return;
      }
      Notification.requestPermission().then(function(permission) {
        if (requestId != permissionRequest) return;
        browserNotificationsEnabled = permission == "granted";
        checkbox.checked = browserNotificationsEnabled;
        status.textContent = browserNotificationsEnabled ? "" : deniedNotificationMessage;
        try {
          if (browserNotificationsEnabled) localStorage.setItem(browserNotificationKey, "1");
        } catch (error) { /* The preference still applies on this page. */ }
      }).catch(function() {
        if (requestId != permissionRequest) return;
        checkbox.checked = browserNotificationsEnabled = false;
        status.textContent = unavailableNotificationMessage;
      });
    });
  }
  window.addEventListener("pagehide", function() {
    browserActiveNotifications.forEach(function(notification) { notification.close(); });
    browserActiveNotifications = [];
  });
}

jQuery(document).ready(function()
{
    initLocalDrafts();
    initCodeTransfer();
    if (typeof initCodeEditors == "function") initCodeEditors();
    initLocalShortcuts();
    initBrowserNotifications();
    $(document).ajaxError(function()
    {
	//alert('ErrorEvent: ' + event + ', Data: ' + data);
        handleError();
    });
});

/*
 * Local variables:
 *  c-basic-offset: "2"
 * End:
 */
