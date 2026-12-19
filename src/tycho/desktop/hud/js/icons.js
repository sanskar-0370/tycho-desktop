const paths = {
  grid:"M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  pulse:"M2 12h5l3-9 4 18 3-9h5",
  core:"M2 12Q12 -4 22 12Q12 28 2 12ZM9 12a3 3 0 1 0 6 0a3 3 0 1 0-6 0",
  focus:"M3 9V4h5m8 0h5v5m0 6v5h-5m-8 0H3v-5M8 12a4 4 0 1 0 8 0a4 4 0 1 0-8 0",
  expand:"M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6",
  settings:"M9 5l1-3h4l1 3 2 1 3-.3 2 3.6-2.5 2v2l2.5 2-2 3.4-3-.7-2 1-1 3h-4l-1-3-2-1-3 .7-2-3.4 2.5-2v-2L2 9.2l2-3.5 3 .3ZM8.5 12a3.5 3.5 0 1 0 7 0a3.5 3.5 0 1 0-7 0",
  grip:"M9 6v.6m6-.6v.6M9 12v.6m6-.6v.6M9 18v.6m6-.6v.6",
  chip:"M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3m-6 14v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3",
  nodes:"M9 2h6v6H9zM2 16h6v6H2zM16 16h6v6h-6zM12 8v4m-7 4v-4h14v4",
  left:"M11 6l-6 6 6 6m7-12-6 6 6 6",right:"M6 6l6 6-6 6m7-12 6 6-6 6",
  screen:"M2 4h20v13H2zM8 21h8m-4-4v4",
  server:"M3 3h18v7H3zM3 14h18v7H3zM6 6.5h2m-2 11h2",
  memory:"M4 6a8 3 0 1 0 16 0a8 3 0 1 0-16 0v12a8 3 0 1 0 16 0V6M4 12a8 3 0 1 0 16 0",
  speaker:"M3 9h4l5-5v16l-5-5H3ZM16 8q4 4 0 8m3-11q7 7 0 14",
  camera:"M2 6h14v12H2zM16 10l6-4v12l-6-4",
  shield:"M12 2l9 4v5q0 6-9 11-9-5-9-11V6zM8 12l3 3 5-6",
  arrow:"M4 12h16m-7-7 7 7-7 7",mic:"M9 6a3 3 0 1 1 6 0v6a3 3 0 0 1-6 0zM5 11a7 7 0 0 0 14 0m-7 7v4",
  layers:"M2 8l10-5 10 5-10 5zM2 12l10 5 10-5M2 16l10 5 10-5",
  clear:"M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15m-8 4v7m4-7v7",x:"M6 6l12 12M18 6 6 18",
  bolt:"M14 2 4 14h7l-1 8 10-12h-7z",plus:"M12 5v14M5 12h14",stop:"M6 6h12v12H6z",
  reset:"M3 5v6h6M3 11a9 9 0 1 1 2 7",search:"M3 10a7 7 0 1 0 14 0a7 7 0 1 0-14 0M15 15l6 6",
  wifi:"M2 8q10-8 20 0M5 12q7-6 14 0M8 16q4-4 8 0M12 20v-.5",music:"M9 17V5l11-2v13M9 17a3.5 3 0 1 1-7 0a3.5 3 0 1 1 7 0M20 16a3.5 3 0 1 1-7 0a3.5 3 0 1 1 7 0",
  mute:"M2 9h5l5-5v16l-5-5H2ZM16 9l6 6m0-6-6 6",
  terminal:"M5 6l6 6-6 6m8 0h7"
};
export function icon(name) {
  const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
  svg.setAttribute("viewBox","0 0 24 24");
  svg.setAttribute("aria-hidden","true");
  const path=document.createElementNS(svg.namespaceURI,"path");
  path.setAttribute("d",paths[name] || paths.terminal);
  svg.append(path);
  return svg;
}
for (const el of document.querySelectorAll("[data-icon]")) el.append(icon(el.dataset.icon));
