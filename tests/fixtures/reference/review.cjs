// Optional authoring check only. CI never loads Node or rewrites the corpus.
const fs = require('node:fs')
const path = require('node:path')
const { buildSchema, parse, validate, version } = require('graphql')
if (version !== '17.1.0') throw new Error('Review with GraphQL.js 17.1.0')
const read = file => fs.readFileSync(path.join(__dirname, file), 'utf8')
const schema = buildSchema(read('schema.graphqls'))
const cases = JSON.parse(read('cases.json'))

// Keep executable semantics and traversal order. Drop spans, descriptions,
// whitespace and block-string spelling. Retain the role even for leaf names.
function normalize(n, role = 'root') {
  const value = n.operation ?? n.value ?? ''
  const children = []
  for (const [key, entries] of Object.entries(n)) {
    if (key === 'loc' || key === 'description') continue
    for (const child of Array.isArray(entries) ? entries : [entries]) {
      if (child?.kind) children.push(normalize(child, key))
    }
  }
  const tag = role[0].toUpperCase() + role.slice(1) + '/' + n.kind
  const leaf = typeof value === 'object' ? '' : String(value)
  return tag + (leaf ? '=' + JSON.stringify(leaf) : '') +
    (children.length ? '(' + children.join(',') + ')' : '')
}

const results = {}
for (const [label, document] of Object.entries(cases)) {
  const tree = parse(document, { noLocation: true })
  const errors = validate(schema, tree)
  results[label] = errors.length ? { accepted: false } : { accepted: true, structure: normalize(tree) }
}
console.log(JSON.stringify({version, results}, null, 2))
