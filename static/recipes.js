let searchText = ''
const portions = n => `<label>Servings<input name="servings" type="number" min="1" max="100000" required value="${n}"></label>`
const cancelButton = '<button type="button" onclick="editor.close()">Cancel</button>'
const recipeById = id => state.recipes.find(r => r.id === id)

function recipeView() {
  root.innerHTML += `<section><div class="row"><h2 class="grow">Recipes</h2>
    <button onclick="importRecipe()">Import from URL</button>
    <button class="primary" onclick="editRecipe()">New recipe</button></div>
    <label>Search by recipe or ingredient<input type="search" value="${esc(searchText)}"
      oninput="searchText=this.value; listRecipes()"></label><div id="library"></div></section>`
  listRecipes()
}

function listRecipes() {
  document.querySelector('#library').innerHTML = state.recipes.filter(r =>
    [r.name, ...r.ingredients.map(i => i.name)].some(n => n.toLowerCase().includes(searchText.trim().toLowerCase()))
  ).map(r => `<div class="item"><div class="grow" style="overflow-wrap:anywhere"><b>${esc(r.name)}</b><br>
    <small>Serves ${r.servings} · ${r.ingredients.length} ingredients</small></div>
    <button onclick="showRecipe(${r.id})">View</button><button onclick="editRecipe(${r.id})">Edit</button></div>`
  ).join('') || (state.recipes.length ? 'No matches.' : 'Add a recipe to start planning meals.')
}

async function saveChanges(path, method, body) {
  await api(path, method, body)
  editor.close()
  await refresh()
}

async function buy(path, body) {
  const result = await api(path, 'POST', body)
  if (!result.count) throw Error('No meals planned this week.')
  editor.close()
  tab = 'Shopping'
  filter = 'all'
  await refresh()
}

function showRecipe(id, servings) {
  const r = recipeById(id)
  editor.innerHTML = `<form style="overflow-wrap:anywhere"><h2>${esc(r.name)}</h2>
    ${portions(servings || r.servings)}<ul></ul>
    <p style="white-space:pre-wrap">${esc(r.instructions)}</p>
    ${r.source_url ? `<a href="${esc(r.source_url)}" target="_blank" rel="noopener noreferrer">Original recipe</a>` : ''}
    <p role="alert"></p><div class="row"><button class="primary">Add to shopping</button>${cancelButton}</div></form>`
  const form = editor.querySelector('form')
  const scale = () => {
    form.querySelector('ul').innerHTML = r.ingredients.map(i =>
      `<li>${Number((i.quantity * form.servings.value / r.servings).toPrecision(6))} ${esc(i.unit)} ${esc(i.name)}</li>`
    ).join('')
  }
  form.servings.oninput = scale
  scale()
  form.onsubmit = e => {
    e.preventDefault()
    run(() => buy('recipes/'+id+'/shop', {servings: +form.servings.value}))
  }
  editor.showModal()
}

function ingredientRow(i = {}) {
  const row = document.createElement('div')
  row.className = 'tile'
  row.innerHTML = `<label>Ingredient<input name="ingredient" required maxlength="150" value="${esc(i.name)}"></label>
    <label>Catalog item<select name="mapping">${opts([['','Match or create by name'], ...state.catalog.map(c => [c.id,c.name])], i.item_id)}</select></label>
    <div class="row"><label>Amount<input name="amount" required type="number" step="any" min="0" value="${i.quantity ?? 1}"></label>
    <label>Unit<input name="unit" required value="${esc(i.unit ?? 'item')}"></label>
    <button type="button">Remove</button></div>`
  row.querySelector('select').onchange = e => {
    const item = state.catalog.find(c => c.id === +e.target.value)
    if (item) {
      row.querySelector('[name=unit]').value = item.unit
      row.querySelector('[name=ingredient]').value ||= item.name
    }
  }
  row.querySelector('button').onclick = () => row.remove()
  editor.querySelector('#ingredients').append(row)
}

function importRecipe() {
  editor.innerHTML = `<form><h2>Import recipe from URL</h2>
    <label>Recipe web address<input type="url" name="url" required placeholder="https://"></label>
    <p role="alert"></p><div class="row"><button class="primary">Import</button>${cancelButton}</div></form>`
  const form = editor.querySelector('form')
  form.onsubmit = e => {
    e.preventDefault()
    const button = form.querySelector('.primary')
    form.querySelector('[role=alert]').textContent = ''
    button.disabled = true
    button.textContent = 'Importing…'
    run(async () => {
      try {
        const draft = await api('recipes/import', 'POST', {url: form.url.value.trim()}).catch(e => {
          throw Error(e.message.includes('schema.org') ? "That page doesn't have a recipe we can read. Add the recipe by hand with New recipe." : e.message)
        })
        editRecipe(undefined, draft)
        editor.querySelector('[role=alert]').textContent = 'Imported from the web. Check the amounts and units, then save.'
      } finally {
        button.disabled = false
        button.textContent = 'Import'
      }
    })
  }
  if (!editor.open) editor.showModal()
}

function editRecipe(id, draft) {
  const r = draft || recipeById(id) || {servings: 2, ingredients: [{}]}
  editor.innerHTML = `<form><h2>${id ? 'Edit' : 'New'} recipe</h2>
    <div class="row"><label>Name<input required maxlength="150" name="title" value="${esc(r.name)}"></label>${portions(r.servings)}</div>
    <label>Source URL (optional)<input type="url" name="source" value="${esc(r.source_url)}"></label>
    <h3>Ingredients</h3><div id="ingredients"></div>
    <div class="row"><button type="button" onclick="ingredientRow()">Add ingredient</button></div>
    <label>Instructions<textarea rows="4" name="steps">${esc(r.instructions)}</textarea></label>
    <p role="alert"></p><div class="row"><button class="primary">Save</button>${cancelButton}
    ${id ? `<button type="button" onclick="if(confirm('Delete this recipe and all its planned meals?')) run(()=>saveChanges('recipes/${id}','DELETE'))">Delete</button>` : ''}</div></form>`
  const rows = r.ingredients.length ? r.ingredients : [{}]
  rows.forEach(ingredientRow)
  editor.querySelector('form').onsubmit = e => {
    e.preventDefault()
    const f = new FormData(e.target)
    const ingredients = [...editor.querySelectorAll('#ingredients .tile')].map(row => {
      const value = name => row.querySelector('[name='+name+']').value
      return {name:value('ingredient'), quantity:+value('amount'), unit:value('unit'), item_id:+value('mapping') || null}
    })
    run(() => saveChanges(id ? 'recipes/'+id : 'recipes', id ? 'PUT' : 'POST', {
      name:f.get('title'), servings:+f.get('servings'), source_url:f.get('source') || null,
      instructions:f.get('steps'), ingredients
    }))
  }
  if (!editor.open) editor.showModal()
}

// Work in local calendar days across daylight saving changes.
const monday = new Date()
monday.setDate(monday.getDate() - (monday.getDay()+6)%7)
function weekDay(offset) {
  const d = new Date(monday)
  d.setDate(d.getDate()+offset)
  return d
}
const isoDay = d => [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-')

function moveWeek(days) {
  monday.setDate(monday.getDate()+days)
  render()
}

async function planView() {
  const start = isoDay(monday)
  const meals = await api('meal-plans?start='+start)
  if (!state || tab !== 'Meal plan' || start !== isoDay(monday)) return
  const days = Array.from({length:7}, (_,i) => {
    const date = weekDay(i), day = isoDay(date)
    return `<section><h2>${date.toLocaleDateString(undefined,{weekday:'long',month:'short',day:'numeric'})}</h2>
      <div class="tiles">${['breakfast','lunch','dinner'].map(slot => {
        const meal = meals.find(m => m.day === day && m.slot === slot)
        const r = meal && recipeById(meal.recipe_id)
        return `<div><h3>${slot}</h3>${r ? `<button style="max-width:100%;overflow-wrap:anywhere" onclick="showRecipe(${r.id},${meal.servings})">${esc(r.name)} · ${meal.servings}</button> ` : ''}
          <button onclick="editMeal('${day}','${slot}',${r?.id},${meal?.servings})">${r?'Change':'+ Plan'}</button></div>`
      }).join('')}</div></section>`
  }).join('')
  root.innerHTML += `<section><h2>Week of ${start}</h2><div class="row">
    <button onclick="moveWeek(-7)">Previous week</button><button onclick="moveWeek(7)">Next week</button>
    <button class="primary" ${meals.length?'':'disabled'} onclick="run(()=>buy('meal-plans/shop?start=${start}'))">Add week to shopping</button></div></section>${days}`
}

function editMeal(day, slot, id, servings) {
  if (!state.recipes.length) { go('Recipes'); editRecipe(); return }
  const path = 'meal-plans/'+day+'/'+slot
  editor.innerHTML = `<form><h2>${day} · ${slot}</h2>
    <label>Recipe<select name="recipe">${opts(state.recipes.map(r=>[r.id,r.name]),id)}</select></label>
    ${portions(servings || state.recipes[0].servings)}<p role="alert"></p>
    <div class="row"><button class="primary">Save</button>${cancelButton}
    ${id ? `<button type="button" onclick="run(()=>saveChanges('${path}','DELETE'))">Clear meal</button>` : ''}</div></form>`
  const form = editor.querySelector('form')
  form.recipe.onchange = () => form.servings.value = recipeById(+form.recipe.value).servings
  form.onsubmit = e => {
    e.preventDefault()
    run(() => saveChanges(path,'PUT',{recipe_id:+form.recipe.value, servings:+form.servings.value}))
  }
  editor.showModal()
}
