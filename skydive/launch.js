// No site access or page scripts. Only Tycho receives commands.
chrome.action.onClicked.addListener(() => {
  chrome.windows.create({
    url: "http://127.0.0.1:8766/skydive", type: "popup", width: 560, height: 370
  });
});
