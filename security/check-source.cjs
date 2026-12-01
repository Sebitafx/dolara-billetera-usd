// Reglas limitadas a llamadas explícitas en los árboles TypeScript de la aplicación.
const fs = require('node:fs');
const path = require('node:path');
const ts = require(require.resolve('typescript', { paths: [path.resolve('backend')] }));
const files = [];
const findings = [];
const rules = {
  eval: ['CWE-95', 'Evaluación dinámica de código', 'Sustituir por operaciones explícitas.'],
  Function: ['CWE-95', 'Construcción dinámica de funciones', 'Usar funciones declaradas.'],
  bypassSecurityTrustHtml: ['CWE-79', 'HTML marcado como confiable', 'Revisar el origen y aplicar el saneamiento de Angular.'],
  bypassSecurityTrustScript: ['CWE-79', 'Script marcado como confiable', 'Eliminar el uso o verificar su origen y necesidad.'],
  bypassSecurityTrustResourceUrl: ['CWE-79', 'URL marcada como confiable', 'Validar los orígenes permitidos.'],
};
function walk(dir) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const name = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(name);
    else if (entry.isFile() && name.endsWith('.ts')) {
      const file = name.split(path.sep).join('/');
      const ast = ts.createSourceFile(file, fs.readFileSync(name, 'utf8'), ts.ScriptTarget.Latest, true);
      if (ast.parseDiagnostics.length) throw new Error('Error de sintaxis en ' + file);
      files.push(file);
      function visit(node) {
        if (ts.isCallExpression(node) || ts.isNewExpression(node)) {
          const expr = node.expression;
          const key = ts.isPropertyAccessExpression(expr) ? expr.name.text : ts.isIdentifier(expr) ? expr.text : '';
          if (Object.hasOwn(rules, key)) {
            const [id, title, action] = rules[key];
            findings.push({ id, title, action, severity: 'MEDIUM', file,
              line: ast.getLineAndCharacterOfPosition(node.getStart(ast)).line + 1, rule: key });
          }
        }
        ts.forEachChild(node, visit);
      }
      visit(ast);
    }
  }
}
for (const dir of ['backend/src', 'frontend/src']) {
  const before = files.length;
  walk(dir);
  if (files.length === before) throw new Error('Sin fuentes en ' + dir);
}
console.log(JSON.stringify({ files, rules: Object.keys(rules), findings }));
