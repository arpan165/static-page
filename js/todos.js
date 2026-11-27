// Todo list tracker that persists to the browser's localStorage.
(() => {
  const STORAGE_KEY = "static-page.todos.v1";

  const form = document.querySelector(".todo-form");
  const input = document.querySelector("#todo-input");
  const list = document.querySelector(".todo-list");
  const count = document.querySelector(".todo-count");
  const clearButton = document.querySelector(".todo-clear");
  const filterButtons = document.querySelectorAll(".todo-filters button");
  const storageNote = document.querySelector(".todo-storage-note");

  if (!form || !input || !list) return;

  let filter = "all";
  let todos = load();

  function load() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      if (!Array.isArray(parsed)) return [];
      return parsed.filter(
        (t) => t && typeof t.id === "string" && typeof t.text === "string"
      );
    } catch {
      showStorageNote("Saved todos could not be read, so the list starts empty.");
      return [];
    }
  }

  function save() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(todos));
    } catch {
      showStorageNote("This browser is not saving todos, so they will be lost on reload.");
    }
  }

  function showStorageNote(message) {
    if (!storageNote) return;
    storageNote.hidden = false;
    storageNote.textContent = message;
  }

  function makeId() {
    if (window.crypto && typeof crypto.randomUUID === "function") {
      return crypto.randomUUID();
    }
    return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
  }

  function commit() {
    save();
    render();
  }

  function addTodo(text) {
    todos.push({ id: makeId(), text, done: false, createdAt: Date.now() });
    commit();
  }

  function toggleTodo(id) {
    const todo = todos.find((t) => t.id === id);
    if (todo) todo.done = !todo.done;
    commit();
  }

  function updateTodo(id, text) {
    const todo = todos.find((t) => t.id === id);
    if (!todo) return;
    if (text) {
      todo.text = text;
    } else {
      todos = todos.filter((t) => t.id !== id);
    }
    commit();
  }

  function deleteTodo(id) {
    todos = todos.filter((t) => t.id !== id);
    commit();
  }

  function visibleTodos() {
    if (filter === "active") return todos.filter((t) => !t.done);
    if (filter === "done") return todos.filter((t) => t.done);
    return todos;
  }

  function renderItem(todo) {
    const li = document.createElement("li");
    li.className = "todo-item";
    li.dataset.id = todo.id;
    li.dataset.done = String(Boolean(todo.done));

    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.className = "todo-check";
    checkbox.checked = Boolean(todo.done);
    checkbox.setAttribute("aria-label", `Mark "${todo.text}" as done`);

    const text = document.createElement("span");
    text.className = "todo-text";
    text.textContent = todo.text;
    text.title = "Double-click to edit";

    const edit = document.createElement("button");
    edit.type = "button";
    edit.className = "todo-edit";
    edit.textContent = "Edit";
    edit.setAttribute("aria-label", `Edit "${todo.text}"`);

    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "todo-delete";
    remove.textContent = "Delete";
    remove.setAttribute("aria-label", `Delete "${todo.text}"`);

    li.append(checkbox, text, edit, remove);
    return li;
  }

  function render() {
    list.replaceChildren(...visibleTodos().map(renderItem));

    const remaining = todos.filter((t) => !t.done).length;
    if (count) {
      count.textContent =
        todos.length === 0
          ? "Nothing to do yet."
          : `${remaining} of ${todos.length} left`;
    }
    if (clearButton) {
      clearButton.hidden = !todos.some((t) => t.done);
    }
    filterButtons.forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.filter === filter));
    });
  }

  function startEditing(li) {
    const id = li.dataset.id;
    const todo = todos.find((t) => t.id === id);
    const text = li.querySelector(".todo-text");
    if (!todo || !text) return;

    const field = document.createElement("input");
    field.type = "text";
    field.className = "todo-edit-input";
    field.value = todo.text;
    field.setAttribute("aria-label", "Edit todo");
    text.replaceWith(field);
    field.focus();
    field.select();

    let finished = false;
    const finish = (keep) => {
      if (finished) return;
      finished = true;
      if (keep) {
        updateTodo(id, field.value.trim());
      } else {
        render();
      }
    };

    field.addEventListener("keydown", (event) => {
      if (event.key === "Enter") finish(true);
      if (event.key === "Escape") finish(false);
    });
    field.addEventListener("blur", () => finish(true));
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const text = input.value.trim();
    if (!text) return;
    addTodo(text);
    form.reset();
    input.focus();
  });

  list.addEventListener("change", (event) => {
    const li = event.target.closest(".todo-item");
    if (li && event.target.matches(".todo-check")) toggleTodo(li.dataset.id);
  });

  list.addEventListener("click", (event) => {
    const li = event.target.closest(".todo-item");
    if (!li) return;
    if (event.target.matches(".todo-delete")) deleteTodo(li.dataset.id);
    if (event.target.matches(".todo-edit")) startEditing(li);
  });

  list.addEventListener("dblclick", (event) => {
    const li = event.target.closest(".todo-item");
    if (li && event.target.matches(".todo-text")) startEditing(li);
  });

  filterButtons.forEach((button) => {
    button.addEventListener("click", () => {
      filter = button.dataset.filter || "all";
      render();
    });
  });

  if (clearButton) {
    clearButton.addEventListener("click", () => {
      todos = todos.filter((t) => !t.done);
      commit();
    });
  }

  // Keep several open tabs in sync.
  window.addEventListener("storage", (event) => {
    if (event.key === STORAGE_KEY) {
      todos = load();
      render();
    }
  });

  render();
})();
