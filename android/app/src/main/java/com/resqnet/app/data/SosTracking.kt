package com.resqnet.app.data

import android.Manifest
import android.annotation.SuppressLint
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.google.android.gms.location.FusedLocationProviderClient
import com.google.android.gms.location.LocationCallback
import com.google.android.gms.location.LocationRequest
import com.google.android.gms.location.LocationResult
import com.google.android.gms.location.LocationServices
import com.google.android.gms.location.Priority
import com.resqnet.app.MainActivity
import com.resqnet.app.R
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import org.json.JSONArray
import kotlin.math.asin
import kotlin.math.cos
import kotlin.math.pow
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * Persistent state for an active SOS tracking session. It is SharedPreferences
 * backed so the foreground service can resume after a process restart
 * (START_STICKY) without losing the cached responder list or the last fix.
 */
object SosTrackingStore {
    private const val PREF = "resqnet_sos_tracking"

    private const val K_ACTIVE = "active"
    private const val K_SOS_ID = "sos_id"
    private const val K_NAME = "name"
    private const val K_TOKEN = "token"
    private const val K_PHONES = "phones"
    private const val K_STARTED_AT = "started_at"
    private const val K_LAST_LAT = "last_lat"
    private const val K_LAST_LON = "last_lon"
    private const val K_LAST_SENT_AT = "last_sent_at"
    private const val K_LAST_SENT_LAT = "last_sent_lat"
    private const val K_LAST_SENT_LON = "last_sent_lon"
    private const val K_SEQ = "seq"

    data class State(
        val sosId: String,
        val name: String,
        val token: String?,
        val phones: List<String>,
        val startedAt: Long,
        val lastLat: Double,
        val lastLon: Double,
        val lastSentAt: Long,
        val lastSentLat: Double,
        val lastSentLon: Double,
        val seq: Int
    )

    fun start(
        context: Context,
        sosId: String,
        name: String,
        token: String?,
        phones: List<String>,
        lat: Double,
        lon: Double
    ) {
        val prefs = context.getSharedPreferences(PREF, Context.MODE_PRIVATE)
        val existing = read(context)
        val sameSession = existing?.sosId == sosId && existing.startedAt > 0
        val editor = prefs.edit()
            .putBoolean(K_ACTIVE, true)
            .putString(K_SOS_ID, sosId)
            .putString(K_NAME, name)
            .putString(K_TOKEN, token)
            .putString(K_PHONES, JSONArray(phones.map { it.trim() }.filter { it.isNotBlank() }.distinct()).toString())
            .putLong(K_LAST_LAT, lat.toRawBits())
            .putLong(K_LAST_LON, lon.toRawBits())
        if (!sameSession) {
            // The caller has just sent the initial SOS SMS, so wait one update
            // interval before the first follow-up instead of duplicating it.
            editor
                .putLong(K_STARTED_AT, System.currentTimeMillis())
                .putLong(K_LAST_SENT_AT, System.currentTimeMillis())
                .putLong(K_LAST_SENT_LAT, lat.toRawBits())
                .putLong(K_LAST_SENT_LON, lon.toRawBits())
                .putInt(K_SEQ, 0)
        }
        editor.apply()
    }

    fun read(context: Context): State? {
        val prefs = context.getSharedPreferences(PREF, Context.MODE_PRIVATE)
        if (!prefs.getBoolean(K_ACTIVE, false)) return null
        val sosId = prefs.getString(K_SOS_ID, null) ?: return null
        val phones = try {
            val array = JSONArray(prefs.getString(K_PHONES, "[]"))
            List(array.length()) { array.optString(it) }.filter { it.isNotBlank() }
        } catch (_: Exception) {
            emptyList()
        }
        return State(
            sosId = sosId,
            name = prefs.getString(K_NAME, "Someone") ?: "Someone",
            token = prefs.getString(K_TOKEN, null)?.takeIf { it.isNotBlank() },
            phones = phones,
            startedAt = prefs.getLong(K_STARTED_AT, 0L),
            lastLat = Double.fromBits(prefs.getLong(K_LAST_LAT, 0L)),
            lastLon = Double.fromBits(prefs.getLong(K_LAST_LON, 0L)),
            lastSentAt = prefs.getLong(K_LAST_SENT_AT, 0L),
            lastSentLat = Double.fromBits(prefs.getLong(K_LAST_SENT_LAT, 0L)),
            lastSentLon = Double.fromBits(prefs.getLong(K_LAST_SENT_LON, 0L)),
            seq = prefs.getInt(K_SEQ, 0)
        )
    }

    fun updateFix(context: Context, lat: Double, lon: Double) {
        context.getSharedPreferences(PREF, Context.MODE_PRIVATE).edit()
            .putLong(K_LAST_LAT, lat.toRawBits())
            .putLong(K_LAST_LON, lon.toRawBits())
            .apply()
    }

    fun markSent(context: Context, lat: Double, lon: Double, seq: Int) {
        context.getSharedPreferences(PREF, Context.MODE_PRIVATE).edit()
            .putLong(K_LAST_SENT_AT, System.currentTimeMillis())
            .putLong(K_LAST_SENT_LAT, lat.toRawBits())
            .putLong(K_LAST_SENT_LON, lon.toRawBits())
            .putInt(K_SEQ, seq)
            .apply()
    }

    fun stop(context: Context) {
        context.getSharedPreferences(PREF, Context.MODE_PRIVATE).edit().clear().apply()
    }
}

/**
 * Foreground SOS tracker. While an SOS is active it keeps receiving GPS fixes
 * and pushes the latest coordinates to the cached responders over SMS, so the
 * last-known-nearby helpers keep getting the victim's current position even
 * when the internet is gone. If connectivity returns it also syncs the
 * position to the API and skips the SMS to save cost.
 */
class SosTrackingService : Service() {

    private lateinit var fused: FusedLocationProviderClient
    private val handler = Handler(Looper.getMainLooper())
    private val scope = CoroutineScope(Dispatchers.IO)
    private var callback: LocationCallback? = null
    private val sendLock = Any()

    private val tick = object : Runnable {
        override fun run() {
            maybeSendUpdate()
            handler.postDelayed(this, TICK_MS)
        }
    }

    private val autoStop = Runnable { stopTracking() }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        fused = LocationServices.getFusedLocationProviderClient(this)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopTracking()
            return START_NOT_STICKY
        }

        val sosId = intent?.getStringExtra(EXTRA_SOS_ID)
        val name = intent?.getStringExtra(EXTRA_NAME)
        val lat = intent?.getDoubleExtra(EXTRA_LAT, Double.NaN) ?: Double.NaN
        val lon = intent?.getDoubleExtra(EXTRA_LON, Double.NaN) ?: Double.NaN
        val token = intent?.getStringExtra(EXTRA_TOKEN)
        val phones = intent?.getStringArrayListExtra(EXTRA_PHONES) ?: emptyList()

        if (sosId != null && name != null) {
            if (phones.isNotEmpty()) ResponderCache.save(this, phones)
            SosTrackingStore.start(
                this, sosId, name, token, phones,
                if (lat.isNaN()) 0.0 else lat,
                if (lon.isNaN()) 0.0 else lon
            )
        }

        if (SosTrackingStore.read(this) == null) {
            stopSelf()
            return START_NOT_STICKY
        }

        startForegroundNotification()
        startLocationUpdates()

        handler.removeCallbacks(tick)
        handler.postDelayed(tick, TICK_MS)
        handler.removeCallbacks(autoStop)
        handler.postDelayed(autoStop, MAX_DURATION_MS)
        return START_STICKY
    }

    override fun onDestroy() {
        handler.removeCallbacks(tick)
        handler.removeCallbacks(autoStop)
        callback?.let {
            try {
                fused.removeLocationUpdates(it)
            } catch (_: Exception) {
            }
        }
        callback = null
        super.onDestroy()
    }

    private fun startForegroundNotification() {
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(
                CHANNEL_ID,
                "SOS location sharing",
                NotificationManager.IMPORTANCE_LOW
            ).apply {
                description = "Keeps sending your updated location to nearby responders"
                setShowBadge(false)
            }
            manager.createNotificationChannel(channel)
        }

        val stopIntent = Intent(this, SosTrackingService::class.java).setAction(ACTION_STOP)
        val stopPending = PendingIntent.getService(
            this,
            2,
            stopIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val openPending = PendingIntent.getActivity(
            this,
            3,
            Intent(this, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
                putExtra("alert_type", "sos")
            },
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val notification = NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_logo_mark)
            .setContentTitle("SOS location sharing active")
            .setContentText("Sending your updated location to nearby responders.")
            .setStyle(NotificationCompat.BigTextStyle().bigText(
                "Your phone is sending updated GPS coordinates to the cached nearby responders. " +
                    "This keeps working without internet."
            ))
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .setContentIntent(openPending)
            .addAction(0, "STOP", stopPending)
            .build()

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(NOTIF_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION)
        } else {
            startForeground(NOTIF_ID, notification)
        }
    }

    @SuppressLint("MissingPermission")
    private fun startLocationUpdates() {
        if (!hasLocationPermission() || callback != null) return
        val request = LocationRequest.Builder(Priority.PRIORITY_HIGH_ACCURACY, UPDATE_INTERVAL_MS)
            .setMinUpdateIntervalMillis(UPDATE_FASTEST_MS)
            .setMinUpdateDistanceMeters(25f)
            .build()
        val listener = object : LocationCallback() {
            override fun onLocationResult(result: LocationResult) {
                val location = result.lastLocation ?: return
                SosTrackingStore.updateFix(this@SosTrackingService, location.latitude, location.longitude)
                maybeSendUpdate()
            }
        }
        callback = listener
        try {
            fused.requestLocationUpdates(request, listener, Looper.getMainLooper())
        } catch (_: Exception) {
            callback = null
        }
    }

    private fun maybeSendUpdate() {
        synchronized(sendLock) {
            val state = SosTrackingStore.read(this) ?: return
            if (state.lastLat == 0.0 && state.lastLon == 0.0) return

            val now = System.currentTimeMillis()
            val dueByTime = state.lastSentAt == 0L || now - state.lastSentAt >= SEND_INTERVAL_MS
            val dueByMove = distanceMeters(
                state.lastSentLat, state.lastSentLon, state.lastLat, state.lastLon
            ) >= SEND_DISTANCE_M
            if (!dueByTime && !dueByMove) return

            val phones = ResponderCache.load(this).ifEmpty { state.phones }
            val canSms = phones.isNotEmpty() &&
                ContextCompat.checkSelfPermission(this, Manifest.permission.SEND_SMS) ==
                PackageManager.PERMISSION_GRANTED && SosSms.smsUnavailableReason(this) == null
            val token = state.token ?: SessionStore(this).getAuthToken()
            val seq = state.seq + 1
            val lat = state.lastLat
            val lon = state.lastLon

            if (hasInternet() && token != null) {
                SosTrackingStore.markSent(this, lat, lon, seq)
                scope.launch {
                    val ok = try {
                        ResQApi.setResponderLocation(token, lat, lon)
                        true
                    } catch (_: Exception) {
                        false
                    }
                    if (!ok && canSms) {
                        SosSms.sendUpdate(this@SosTrackingService, phones, state.name, lat, lon, state.sosId, seq)
                    }
                }
            } else if (canSms) {
                val sent = SosSms.sendUpdate(this, phones, state.name, lat, lon, state.sosId, seq)
                if (sent > 0) SosTrackingStore.markSent(this, lat, lon, seq)
            }
            Unit
        }
    }

    private fun stopTracking() {
        handler.removeCallbacks(tick)
        handler.removeCallbacks(autoStop)
        callback?.let {
            try {
                fused.removeLocationUpdates(it)
            } catch (_: Exception) {
            }
        }
        callback = null
        SosTrackingStore.stop(this)
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun hasLocationPermission(): Boolean =
        ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) ==
            PackageManager.PERMISSION_GRANTED ||
            ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_COARSE_LOCATION) ==
            PackageManager.PERMISSION_GRANTED

    private fun hasInternet(): Boolean = try {
        val manager = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val network = manager.activeNetwork
        val capabilities = network?.let { manager.getNetworkCapabilities(it) }
        capabilities?.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) == true
    } catch (_: Exception) {
        false
    }

    private fun distanceMeters(lat1: Double, lon1: Double, lat2: Double, lon2: Double): Double {
        if ((lat1 == 0.0 && lon1 == 0.0) || (lat2 == 0.0 && lon2 == 0.0)) return Double.MAX_VALUE
        val radius = 6_371_000.0
        val dLat = Math.toRadians(lat2 - lat1)
        val dLon = Math.toRadians(lon2 - lon1)
        val a = sin(dLat / 2).pow(2) +
            cos(Math.toRadians(lat1)) * cos(Math.toRadians(lat2)) * sin(dLon / 2).pow(2)
        return 2 * radius * asin(sqrt(a))
    }

    companion object {
        const val ACTION_START = "com.resqnet.app.SOS_TRACK_START"
        const val ACTION_STOP = "com.resqnet.app.SOS_TRACK_STOP"

        private const val CHANNEL_ID = "resqnet_sos_tracking"
        private const val NOTIF_ID = 43
        private const val EXTRA_SOS_ID = "sos_id"
        private const val EXTRA_NAME = "name"
        private const val EXTRA_LAT = "lat"
        private const val EXTRA_LON = "lon"
        private const val EXTRA_TOKEN = "token"
        private const val EXTRA_PHONES = "phones"

        private const val TICK_MS = 30_000L
        private const val UPDATE_INTERVAL_MS = 30_000L
        private const val UPDATE_FASTEST_MS = 15_000L
        private const val SEND_INTERVAL_MS = 2 * 60 * 1000L
        private const val SEND_DISTANCE_M = 100.0
        private const val MAX_DURATION_MS = 30 * 60 * 1000L

        fun start(
            context: Context,
            sosId: String,
            name: String,
            latitude: Double,
            longitude: Double,
            token: String?,
            phones: List<String>
        ) {
            val intent = Intent(context, SosTrackingService::class.java).apply {
                action = ACTION_START
                putExtra(EXTRA_SOS_ID, sosId)
                putExtra(EXTRA_NAME, name)
                putExtra(EXTRA_LAT, latitude)
                putExtra(EXTRA_LON, longitude)
                putExtra(EXTRA_TOKEN, token)
                putStringArrayListExtra(EXTRA_PHONES, ArrayList(phones))
            }
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    context.startForegroundService(intent)
                } else {
                    context.startService(intent)
                }
            } catch (_: Exception) {
            }
        }

        fun stop(context: Context) {
            try {
                context.startService(
                    Intent(context, SosTrackingService::class.java).setAction(ACTION_STOP)
                )
            } catch (_: Exception) {
            }
        }
    }
}
