# Static Page

A small static website boilerplate: one HTML file, one stylesheet, and one script. There is no build step.

## Run locally

Open `index.html` in a browser, or serve the folder:

```bash
python3 -m http.server 8080
```

Then visit http://localhost:8080.

## Layout

- `index.html` — page structure
- `css/styles.css` — layout and visual styles
- `js/main.js` — menu toggle, footer year, and a local form note
- `js/todos.js` — todo list tracker saved to the browser's `localStorage`

## Todo tracker

The **Todos** section lets you add, edit, tick off, filter, and delete tasks.

- Todos are stored in `localStorage` under the key `static-page.todos.v1`, so they
  survive reloads and browser restarts but stay on this browser and device only.
- Edit a todo with its **Edit** button or by double-clicking its text. Press Enter
  to save and Escape to cancel. Saving empty text deletes the todo.
- Open tabs stay in sync through the `storage` event.
- To reset the list, run `localStorage.removeItem("static-page.todos.v1")` in the
  browser console, or clear the site's data.
