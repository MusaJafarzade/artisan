// НАСТРОЙКИ
// Секреты не хранятся в коде. Задайте их в редакторе Apps Script:
// Project Settings (⚙️) → Script Properties → Add script property:
//   SPREADSHEET_ID — ID Google-таблицы с заказами
//   TG_TOKEN       — токен Telegram-бота (новый, после /revoke в @BotFather)
//   CHAT_ID        — ID чата для уведомлений
function getConfig_(key) {
  var value = PropertiesService.getScriptProperties().getProperty(key);
  if (!value) {
    throw new Error("Не задано свойство скрипта " + key + " (Project Settings → Script Properties)");
  }
  return value;
}

function doPost(e) {
  // 1. Создаем ответ
  var output = ContentService.createTextOutput(JSON.stringify({"status": "success"}));
  output.setMimeType(ContentService.MimeType.JSON);

  // 2. Добавляем "разрешения" для любого сайта
  output.addHeader("Access-Control-Allow-Origin", "*");
  output.addHeader("Access-Control-Allow-Methods", "POST, GET, OPTIONS");
  output.addHeader("Access-Control-Allow-Headers", "Content-Type");

  return output;
}

function doOptions(e) {
  var output = ContentService.createTextOutput("");
  output.addHeader("Access-Control-Allow-Origin", "*");
  output.addHeader("Access-Control-Allow-Methods", "POST, GET, OPTIONS");
  output.addHeader("Access-Control-Allow-Headers", "Content-Type");
  return output;
}
function doGet() {
  return HtmlService.createHtmlOutputFromFile('index')
    .setTitle('Artisan & Co')
    .addMetaTag('viewport', 'width=device-width, initial-scale=1');
}

function processOrder(orderData) {
  try {
    var ss = SpreadsheetApp.openById(getConfig_("SPREADSHEET_ID"));
    // Берем первый лист в таблице, чтобы не было ошибок с именами
    var sheet = ss.getSheets()[0]; 
    
    // Добавляем заголовки, если лист пуст
    if (sheet.getLastRow() === 0) {
      sheet.appendRow(["Order ID", "Date & Time", "Customer Name", "Phone Number", "Telegram Username", "Cart Details", "Total Amount", "Order Status"]);
    }
    
    var orderId = "ORD-" + new Date().getTime().toString().slice(-6);
    
    // Пишем в таблицу
    sheet.appendRow([
      orderId, 
      new Date(), 
      orderData.name, 
      orderData.phone, 
      "", 
      orderData.cartItems, 
      orderData.total, 
      "New"
    ]);
    
    // Отправляем уведомление
    sendTelegramNotification(orderId, orderData);
    
    return "SUCCESS";
  } catch (e) {
    return "ERROR: " + e.toString();
  }
}

function sendTelegramNotification(orderId, orderData) {
  var message = "🔔 *Тестовый заказ:* " + orderId;
  var url = "https://api.telegram.org/bot" + getConfig_("TG_TOKEN") + "/sendMessage?chat_id=" + getConfig_("CHAT_ID") + 
            "&text=" + encodeURIComponent(message) + "&parse_mode=Markdown";
  
  var response = UrlFetchApp.fetch(url);
  Logger.log("Ответ от ТГ: " + response.getContentText());
}
