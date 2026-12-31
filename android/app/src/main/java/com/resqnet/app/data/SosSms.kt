package com.resqnet.app.data

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.RingtoneManager
import android.os.Build
import android.telephony.SmsManager
import android.provider.Telephony
import androidx.core.app.NotificationCompat
import com.resqnet.app.MainActivity
import com.resqnet.app.R
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.random.Random

/** Shared screaming-alarm notification used by both FCM pushes and SOS SMS. */
object SosAlarm {
    const val CHANNEL_ID = "resqnet_sos_channel_high"
    const val UPDATE_CHANNEL_ID = "resqnet_sos_update"

    fun ensureChannel(context: Context, manager: NotificationManager) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val alarmSound = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)
            val channel = NotificationChannel(
                CHANNEL_ID,
                "ResQNet High-Priority Emergency Alerts",
                NotificationManager.IMPORTANCE_HIGH
            ).apply {
                description = "Critical SOS alerts and responder emergency dispatch"
                enableVibration(true)
                vibrationPattern = longArrayOf(0, 1000, 500, 1000, 500, 1000)
                setSound(
                    alarmSound, AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_NOTIFICATION_RINGTONE)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                        .build()
                )
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                    setBypassDnd(true)
                }
                lockscreenVisibility = NotificationCompat.VISIBILITY_PUBLIC
            }
            manager.createNotificationChannel(channel)
        }
    }

    fun show(context: Context, title: String, message: String) {
        val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        ensureChannel(context, manager)

        val intent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra("alert_type", "sos")
        }
        val pendingIntent = PendingIntent.getActivity(
            context,
            System.currentTimeMillis().toInt(),
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val alarmSound = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)
            ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION)

        val builder = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_logo_mark)
            .setContentTitle(title)
            .setContentText(message)
            .setStyle(NotificationCompat.BigTextStyle().bigText(message))
            .setAutoCancel(true)
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setCategory(NotificationCompat.CATEGORY_ALARM)
            .setDefaults(NotificationCompat.DEFAULT_ALL)
            .setSound(alarmSound)
            .setVibrate(longArrayOf(0, 1000, 500, 1000, 500, 1000))
            .setContentIntent(pendingIntent)
            .setFullScreenIntent(pendingIntent, true)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)

        manager.notify(System.currentTimeMillis().toInt(), builder.build())
    }

    /**
     * Silent update for an already-alarming SOS: refreshes the coordinates in
     * the responder's notification without sounding the alarm again.
     */
    fun showUpdate(context: Context, requester: String, latitude: Double, longitude: Double, sosId: String) {
        val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(
                UPDATE_CHANNEL_ID,
                "ResQNet SOS location updates",
                NotificationManager.IMPORTANCE_LOW
            ).apply { description = "Silent location updates for an active SOS" }
            manager.createNotificationChannel(channel)
        }
        val intent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra("alert_type", "sos")
        }
        val pendingIntent = PendingIntent.getActivity(
            context,
            sosId.hashCode(),
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val notification = NotificationCompat.Builder(context, UPDATE_CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_logo_mark)
            .setContentTitle("SOS location updated")
            .setContentText("$requester is now at %.4f, %.4f".format(Locale.US, latitude, longitude))
            .setStyle(
                NotificationCompat.BigTextStyle().bigText(
                    "$requester moved to %.5f, %.5f (SOS #%s)".format(Locale.US, latitude, longitude, sosId)
                )
            )
            .setAutoCancel(true)
            .setOnlyAlertOnce(true)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .setContentIntent(pendingIntent)
            .build()
        manager.notify(sosId.hashCode(), notification)
    }
}

/** Layer 2 — direct SMS fallback: victim's phone texts nearby responders with no internet. */
object SosSms {
    const val MARKER = "RESQMESH SOS:"

    fun smsUnavailableReason(context: Context): String? {
        val airplane = try {
            android.provider.Settings.Global.getInt(context.contentResolver, android.provider.Settings.Global.AIRPLANE_MODE_ON, 0) == 1
        } catch (_: Exception) { false }
        if (airplane) return "Airplane mode is on — SMS cannot be sent. Turn on Bluetooth for nearby mesh alerts."
        val telephony = context.getSystemService(Context.TELEPHONY_SERVICE) as? android.telephony.TelephonyManager
        val simReady = telephony?.simState == android.telephony.TelephonyManager.SIM_STATE_READY
        if (!simReady) return "No SIM signal — SMS cannot be sent. Turn on Bluetooth for nearby mesh alerts."
        return null
    }

    private const val ID_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"

    /** Stable per-emergency id so follow-up location updates can refresh one alert. */
    fun newSosId(): String =
        (1..6).map { ID_ALPHABET[Random.nextInt(ID_ALPHABET.length)] }.joinToString("")

    fun buildMessage(name: String, latitude: Double, longitude: Double, sosId: String? = null): String {
        val mapLink = "https://maps.google.com/?q=$latitude,$longitude"
        val id = if (sosId.isNullOrBlank()) "" else " #$sosId"
        return "$MARKER $name needs help NOW!$id Location: $latitude,$longitude Map: $mapLink"
    }

    fun buildUpdateMessage(
        name: String,
        latitude: Double,
        longitude: Double,
        sosId: String,
        seq: Int
    ): String {
        val mapLink = "https://maps.google.com/?q=$latitude,$longitude"
        val time = SimpleDateFormat("HH:mm", Locale.getDefault()).format(Date())
        return "$MARKER $name UPDATE $seq #$sosId Location: $latitude,$longitude Map: $mapLink ($time)"
    }

    /** Sends the SOS SMS to every phone number and returns how many were dispatched. */
    fun send(
        context: Context,
        phones: List<String>,
        name: String,
        latitude: Double,
        longitude: Double,
        sosId: String? = null
    ): Int = sendRaw(context, phones, buildMessage(name, latitude, longitude, sosId))

    /** Sends a follow-up "current location changed" SMS for an active SOS. */
    fun sendUpdate(
        context: Context,
        phones: List<String>,
        name: String,
        latitude: Double,
        longitude: Double,
        sosId: String,
        seq: Int
    ): Int = sendRaw(context, phones, buildUpdateMessage(name, latitude, longitude, sosId, seq))

    private fun sendRaw(context: Context, phones: List<String>, message: String): Int {
        val smsManager = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            context.getSystemService(SmsManager::class.java)
        } else {
            @Suppress("DEPRECATION")
            SmsManager.getDefault()
        } ?: return 0
        var sent = 0
        var requestCode = (System.currentTimeMillis() % 30000).toInt()
        val seen = mutableSetOf<String>()
        for (phone in phones) {
            val target = phone.trim()
            if (target.isEmpty() || !seen.add(target)) continue
            try {
                val sentIntent = PendingIntent.getBroadcast(
                    context,
                    requestCode++,
                    Intent(context, SmsResultReceiver::class.java).putExtra("to", target),
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
                )
                smsManager.sendTextMessage(target, null, message, sentIntent, null)
                sent++
            } catch (_: Exception) {
            }
        }
        return sent
    }
}

/** Logs the radio's verdict for every dispatched SOS SMS (emulators cannot route SMS between AVDs). */
class SmsResultReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val target = intent.getStringExtra("to") ?: "unknown"
        when (resultCode) {
            android.app.Activity.RESULT_OK -> android.util.Log.d("ResQSMS", "SMS to $target accepted by radio")
            else -> android.util.Log.w("ResQSMS", "SMS to $target FAILED (result=$resultCode) — no SIM/radio on this device")
        }
    }
}

/** Receives SOS SMS on the responder's phone (works even when the internet is down). */
class SmsSosReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Telephony.Sms.Intents.SMS_RECEIVED_ACTION) return

        // Modern Android strips SMS content from this broadcast for non-default
        // SMS apps (extras flag STRIPPED=1) — fall back to the SMS inbox.
        val pduBody = Telephony.Sms.Intents.getMessagesFromIntent(intent)
            ?.joinToString("") { it.displayMessageBody ?: "" }
            .orEmpty()
        val body = if (pduBody.contains(SosSms.MARKER)) pduBody else readLatestInbox(context).orEmpty()
        if (!body.contains(SosSms.MARKER)) return

        val requester = Regex("${SosSms.MARKER}\\s*(.+?)\\s+(?:needs|UPDATE)")
            .find(body)?.groupValues?.get(1)?.take(40) ?: "Someone"
        val sosId = Regex("#([A-Za-z0-9]{4,16})").find(body)?.groupValues?.get(1)
        val coordinates = Regex("(-?\\d+\\.\\d+)\\s*,\\s*(-?\\d+\\.\\d+)").find(body)?.groupValues
        val latitude = coordinates?.get(1)?.toDoubleOrNull() ?: return
        val longitude = coordinates?.get(2)?.toDoubleOrNull() ?: return

        EmergencyStore.post(
            EmergencyStore.EmergencyInfo(
                requester = requester,
                latitude = latitude,
                longitude = longitude,
                distanceKm = 0.0,
                receivedAt = System.currentTimeMillis()
            )
        )

        val isUpdate = sosId != null && SosSeen.has(context, sosId)
        if (isUpdate) {
            // Same emergency, newer coordinates: refresh silently instead of
            // sounding the screaming alarm again.
            SosAlarm.showUpdate(context, requester, latitude, longitude, sosId!!)
        } else {
            if (sosId != null) SosSeen.mark(context, sosId)
            SosAlarm.show(
                context,
                "🚨 EMERGENCY SOS! (via SMS)",
                "$requester needs urgent help! 📍 Location: %.4f, %.4f".format(Locale.US, latitude, longitude)
            )
        }
    }

    private fun readLatestInbox(context: Context): String? {
        return try {
            context.contentResolver.query(
                Telephony.Sms.CONTENT_URI,
                arrayOf(Telephony.Sms.BODY),
                null,
                null,
                "${Telephony.Sms.DATE} DESC"
            )?.use { cursor ->
                var checked = 0
                while (cursor.moveToNext() && checked < 10) {
                    checked++
                    val text = cursor.getString(0) ?: continue
                    if (text.contains(SosSms.MARKER)) return text
                }
            }
            null
        } catch (_: Exception) {
            null
        }
    }
}

/** Remembers which SOS ids this phone already alarmed for, so SMS updates stay silent. */
private object SosSeen {
    private const val PREF = "resqnet_sos_seen"
    private const val KEY_IDS = "ids"
    private const val TTL_MS = 60 * 60 * 1000L

    fun has(context: Context, sosId: String): Boolean {
        val prefs = context.getSharedPreferences(PREF, Context.MODE_PRIVATE)
        val now = System.currentTimeMillis()
        val ids = try {
            JSONObject(prefs.getString(KEY_IDS, "{}") ?: "{}")
        } catch (_: Exception) {
            return false
        }
        val stale = mutableListOf<String>()
        val keys = ids.keys()
        while (keys.hasNext()) {
            val key = keys.next()
            if (now - ids.optLong(key, 0L) > TTL_MS) stale.add(key)
        }
        stale.forEach { ids.remove(it) }
        if (stale.isNotEmpty()) prefs.edit().putString(KEY_IDS, ids.toString()).apply()
        return ids.optLong(sosId, 0L) > 0
    }

    fun mark(context: Context, sosId: String) {
        val prefs = context.getSharedPreferences(PREF, Context.MODE_PRIVATE)
        val ids = try {
            JSONObject(prefs.getString(KEY_IDS, "{}") ?: "{}")
        } catch (_: Exception) {
            JSONObject()
        }
        val now = System.currentTimeMillis()
        val stale = mutableListOf<String>()
        val keys = ids.keys()
        while (keys.hasNext()) {
            val key = keys.next()
            if (now - ids.optLong(key, 0L) > TTL_MS) stale.add(key)
        }
        stale.forEach { ids.remove(it) }
        ids.put(sosId, now)
        prefs.edit().putString(KEY_IDS, ids.toString()).apply()
    }
}
