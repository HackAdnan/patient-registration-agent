// Show timestamps in the viewer's own timezone. Without JavaScript they stay in UTC.
const format = new Intl.DateTimeFormat("en-US", { dateStyle: "medium", timeStyle: "short" });
for (const element of document.querySelectorAll("time[datetime]")) {
  element.textContent = format.format(new Date(element.dateTime));
}

// Coming back to the tab after a test call should show the new record.
let hiddenAt = 0;
document.addEventListener("visibilitychange", () => {
  if (document.hidden) {
    hiddenAt = Date.now();
  } else if (hiddenAt && Date.now() - hiddenAt > 5000) {
    location.reload();
  }
});
