const action = browser.browserAction;

action.onClicked.addListener(async tab => {
  const tabId = tab.id;
  let text = "!";
  let title = "Откройте страницу результатов поиска RuTracker";
  try {
    const url = new URL(tab.url);
    if (url.origin === "https://rutracker.org" && url.pathname === "/forum/tracker.php") {
      const [page] = await browser.tabs.executeScript(tabId, { file: "results.js" });
      if (page) {
        title = "Не удалось передать результаты локальному приложению";
        const reply = await browser.runtime.sendNativeMessage("movie_handler.share_search", page);
        if (reply.ok) {
          text = String(reply.count);
          title = `Боту передано раздач: ${text}. Доступны 15 минут.`;
        }
      }
    }
  } catch {
    // Do not log page contents, browsing URLs or local paths.
  }
  await action.setBadgeBackgroundColor({ tabId, color: text === "!" ? "#a02020" : "#12663a" });
  await action.setBadgeText({ tabId, text });
  await action.setTitle({ tabId, title });
});
