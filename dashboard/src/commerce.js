import {canAccessPage} from './roles.js'

export const LOW_STOCK=3
export const CHANNELS=[['miniapp','Mini App'],['bot','Telegram-бот'],['website','Сайт'],['unknown','Не визначено']]
export function orderChannel(order) {
  const {source='',channel='',session_id=''}=order.attribution || {}
  const explicit={telegram_bot:'bot',telegram_miniapp:'miniapp',elfar_website:'website'}[channel]
  if(explicit)return explicit
  if(source==='telegram_bot')return 'bot'
  if(['telegram','miniapp','telegram_miniapp'].includes(source) || session_id)return 'miniapp'
  return 'unknown'
}
export const channelLabel=order=>CHANNELS.find(([key])=>key===orderChannel(order))[1]
const words=value=>String(value || '').trim().replace(/\s+/g,' ')
export function recipientName(order) {
  let name=words(order.contact_name)
  const surname=words(order.contact_surname),patronymic=words(order.contact_patronymic)
  if(surname && !name.startsWith(surname+' '))name=words(surname+' '+name)
  if(patronymic && !name.endsWith(' '+patronymic) && name!==patronymic)name=words(name+' '+patronymic)
  return name || 'Ім’я не вказано'
}
/** Name to show: Telegram name, else the name from the Google sign-in. */
export function customerName(user={}) {
  return (user?.first_name || '').trim() || (user?.display_name || '').trim() || (Number(user?.tg_id)<0 ? 'Покупець сайту' : 'Без імені')
}
/** Second line: email from Google, @username or Telegram id, phone. */
export function customerSubtitle(user={}) {
  // Покупці сайту мають від'ємний технічний tg_id: це не Telegram-профіль.
  const contact=user?.email || (user?.username ? '@'+user.username : user?.tg_id>0 ? `Telegram ${user.tg_id}` : user?.tg_id<0 ? `Покупець сайту #${user.id}` : '')
  return [contact, user?.phone].filter(Boolean).join(' · ')
}
export function customerContact(user={}) {
  if(!user?.tg_id)return 'Контакт не вказано'
  return user.username?'@'+user.username:'Telegram підключено'
}
export function phoneHref(value) {
  const clean=String(value || '').replace(/[\s().-]/g,'')
  return /^\+?[0-9]{5,15}$/.test(clean)?'tel:'+clean:undefined
}
export function paymentMeta(method) {
  return {cod:{title:'Оплата при отриманні',hint:'Накладений платіж',icon:'📦'},card:{title:'Переказ за реквізитами',hint:'Після підтвердження менеджером',icon:'💳'}}[method] || {title:'Спосіб оплати не вказано',hint:'Уточніть у покупця',icon:'?'}
}
export function inventoryState(product) {
  if(!product.is_active)return {tone:'hidden',label:'Прихований'}
  if(Number(product.price)<=0)return {tone:'bad',label:'Без ціни'}
  if(Number(product.stock)<=0)return {tone:'bad',label:'Немає в наявності'}
  if(Number(product.stock)<=LOW_STOCK)return {tone:'warn',label:'Закінчується'}
  return {tone:'ok',label:'У наявності'}
}
export function publicationState(product) {
  const visible=Boolean(product.is_active && Number(product.price)>0 && String(product.name || '').trim())
  const buyable=visible && Number(product.stock)>0
  return {visible,buyable,label:!visible?'Не опубліковано в магазині':buyable?'Доступний у магазині':'У магазині, немає в наявності'}
}
// Ті самі правила, що в backend/shop/services/product_quality.py.
export const SITE_RULES={nameMin:3,descriptionMin:80}
export const SITE_ISSUES={name:`Назва коротша за ${SITE_RULES.nameMin} символи`,price:'Немає ціни',photo:'Немає фото',description:`Опис коротший за ${SITE_RULES.descriptionMin} символів`,category:'Не вибрано категорію чи субкатегорію'}
/** Чого бракує картці для сайту — живий розрахунок для форми (сервер рахує так само). */
export function siteIssues(form){
  const text=(v)=>String(v||'').trim()
  const issues=[]
  if(text(form.name).length<SITE_RULES.nameMin)issues.push('name')
  if(!(Number(form.price)>0))issues.push('price')
  if(!text(form.photo_url)&&!form.has_photo)issues.push('photo')
  if(text(form.description).length<SITE_RULES.descriptionMin)issues.push('description')
  if(!form.category_id&&!form.subcategory_id)issues.push('category')
  return issues
}
/** Стан товару на сайті Vaporka і в Telegram (бот + Mini App). */
export function channelState(product){
  const issues=product.site_issues||siteIssues(product)
  const active=Boolean(product.is_active&&Number(product.price)>0)
  const site=!product.is_active?{tone:'hidden',label:'Прихований'}:issues.length?{tone:'warn',label:'Потребує уваги'}:product.on_site===false?{tone:'hidden',label:'Категорія прихована на сайті'}:{tone:'ok',label:'Показується'}
  const miniapp=!active?{tone:'hidden',label:product.is_active?'Без ціни':'Прихований'}:product.in_miniapp===false?{tone:'hidden',label:'Категорія прихована в Mini App'}:{tone:'ok',label:'Показується'}
  return {site,miniapp,issues}
}
export const INVENTORY=[['attention','Потребує уваги (не на сайті)'],['available','У наявності'],['low','Залишок до 3 шт.'],['out','Немає в наявності'],['unpriced','Активні без ціни'],['missing_photos','Без зображення'],['hidden','Приховані']]

// Меню панелі: щоденна робота згори, система й довідка внизу.
// keywords — синоніми для швидкого пошуку розділів (Ctrl+K), не показуються в меню.
const groups=[
  {id:'work',title:'Робота',items:[['/','Огляд магазину',null,'головна дашборд статистика сьогодні'],['/orders','Замовлення','orders','нові заказ ттн відправка оплата'],['/support','Підтримка','support','чат повідомлення звернення питання'],['/customers','Клієнти',null,'покупці користувачі crm телефон']]},
  {id:'catalog',title:'Каталог',items:[['/catalog','Товари та залишки',null,'товар ціна склад наявність категорії фото імпорт'],['/reviews','Відгуки',null,'оцінки рейтинг модерація']]},
  {id:'marketing',title:'Маркетинг',items:[['/promotions','Акції',null,'знижки безкоштовна доставка'],['/promos','Промокоди',null,'купон код знижка'],['/broadcasts','Розсилки',null,'повідомлення телеграм розіслати сегмент'],['/landing-pages','Промосторінки',null,'лендінг домен cloudflare сторінка']]},
  {id:'site',title:'Сайт і SEO',items:[['/blog','Блог',null,'статті пости'],['/documents','Документи',null,'оферта умови доставка повернення конфіденційність'],['/seo','SEO та індексація',null,'google пошук sitemap indexnow мета']]},
  {id:'analytics',title:'Аналітика',items:[['/funnel','Воронка продажів',null,'конверсія відвідування кошик оформлення']]},
  {id:'system',title:'Система',items:[['/settings','Налаштування',null,'параметри конфігурація'],['/operators','Команда та доступ',null,'менеджери оператори ролі паролі'],['/bots','Боти',null,'telegram токен бот'],['/logs','Журнал',null,'помилки логи події безпека'],['/backups','Резервні копії',null,'бекап база відновлення дамп']]},
  {id:'help',title:'Довідка',items:[['/instructions','Інструкції',null,'допомога як посібник']]},
]
export const NAV_GROUP_IDS=groups.map(group=>group.id)
export function navigationFor(role) {
  return groups.map(group=>({...group,items:group.items.filter(([to])=>canAccessPage(role,to)).map(([to,label,badge,keywords])=>({to,label,badge,keywords:keywords||'',end:to==='/'}))})).filter(group=>group.items.length)
}
/** Група, у якій лежить сторінка (для автоматичного розгортання згорнутої групи). */
export function groupOfPath(role,pathname) {
  const path=String(pathname||'/')
  const groupsForRole=navigationFor(role)
  const exact=groupsForRole.find(group=>group.items.some(item=>item.to===path))
  if(exact)return exact.id
  const nested=groupsForRole.find(group=>group.items.some(item=>item.to!=='/' && path.startsWith(item.to+'/')))
  return nested?.id || null
}
const normalize=value=>String(value||'').toLocaleLowerCase('uk-UA').replace(/[’ʼ']/g,'').replace(/\s+/g,' ').trim()
/**
 * Цілі швидкого пошуку: розділи меню й (для адміністраторів) розділи налаштувань.
 * settings — [{id,label,description,sysadmin}] з settingsModel, щоб не тягнути його сюди.
 */
export function commandTargets(role,settings=[]) {
  const pages=navigationFor(role).flatMap(group=>group.items.map(item=>({to:item.to,label:item.label,group:group.title,keywords:item.keywords})))
  const admin=role==='admin' || role==='shop_admin'
  const sections=admin && canAccessPage(role,'/settings') ? settings.filter(item=>!item.sysadmin || role==='admin').map(item=>({to:`/settings?section=${item.id}`,label:`Налаштування: ${item.label}`,group:'Налаштування',keywords:item.description||''})) : []
  return [...pages,...sections]
}
/** Пошук: усі слова запиту мають знайтися в назві, групі чи синонімах; збіг на початку назви — вище. */
export function searchCommands(targets,query) {
  const words=normalize(query).split(' ').filter(Boolean)
  if(!words.length)return targets
  return targets.map((target,index)=>{
    const label=normalize(target.label),hay=`${label} ${normalize(target.group)} ${normalize(target.keywords)}`
    if(!words.every(word=>hay.includes(word)))return null
    const score=(label.startsWith(words[0])?0:label.includes(words[0])?1:2)
    return {target,score,index}
  }).filter(Boolean).sort((a,b)=>a.score-b.score || a.index-b.index).map(item=>item.target)
}
