package id.studyflow.ui.settings

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewModelScope
import id.studyflow.config.AppConfig
import id.studyflow.data.AppClock
import id.studyflow.data.reminders.ReminderService
import id.studyflow.data.repository.SettingsRepository
import id.studyflow.domain.ThemeMode
import id.studyflow.domain.formatDateTime
import id.studyflow.ui.account.AccountSection
import id.studyflow.ui.components.GroupLabel
import id.studyflow.ui.components.heading
import id.studyflow.ui.theme.ContentWidth
import id.studyflow.ui.theme.Spacing
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch
import org.koin.compose.viewmodel.koinViewModel

data class SettingsUiState(val themeMode: ThemeMode = ThemeMode.SYSTEM, val timeZoneId: String = "", val remindersEnabled: Boolean = true)

class SettingsViewModel(private val settings: SettingsRepository, private val reminders: ReminderService, clock: AppClock) : ViewModel() {
    private val zone = clock.currentZone()

    val state: StateFlow<SettingsUiState> = combine(settings.observeThemeMode(), reminders.observeEnabled()) { theme, on ->
        SettingsUiState(theme, zone.id, on)
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), SettingsUiState())

    fun setReminders(enabled: Boolean) {
        viewModelScope.launch { reminders.setEnabled(enabled) }
    }

    fun formatTime(epochMillis: Long): String = formatDateTime(epochMillis, zone)

    fun setTheme(mode: ThemeMode) {
        viewModelScope.launch { settings.setThemeMode(mode) }
    }
}

private val themeLabels = mapOf(ThemeMode.SYSTEM to "Sistem", ThemeMode.LIGHT to "Terang", ThemeMode.DARK to "Gelap")

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsScreen(onOpenAuth: () -> Unit, onOpenConflicts: () -> Unit) {
    val viewModel = koinViewModel<SettingsViewModel>()
    val state by viewModel.state.collectAsStateWithLifecycle()

    Scaffold(topBar = { TopAppBar(title = { Text("Pengaturan", Modifier.heading()) }) }) { padding ->
        Box(Modifier.fillMaxSize().padding(padding), contentAlignment = Alignment.TopCenter) {
            Column(
                Modifier.widthIn(max = ContentWidth.form).fillMaxWidth().verticalScroll(rememberScrollState()).padding(Spacing.lg),
                verticalArrangement = Arrangement.spacedBy(16.dp),
            ) {
                GroupLabel("Tampilan")
                SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
                    ThemeMode.entries.forEachIndexed { index, mode ->
                        SegmentedButton(
                            selected = state.themeMode == mode,
                            onClick = { viewModel.setTheme(mode) },
                            shape = SegmentedButtonDefaults.itemShape(index, ThemeMode.entries.size),
                        ) { Text(themeLabels.getValue(mode)) }
                    }
                }
                HorizontalDivider()
                GroupLabel("Notifikasi")
                Row(
                    Modifier.fillMaxWidth().toggleable(
                        value = state.remindersEnabled,
                        role = Role.Switch,
                        onValueChange = viewModel::setReminders,
                    ),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(Spacing.md),
                ) {
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text("Pengingat tenggat tugas", style = MaterialTheme.typography.bodyLarge)
                        Text(
                            "24 jam dan 1 jam sebelum tenggat tugas yang belum selesai.",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    Switch(checked = state.remindersEnabled, onCheckedChange = null)
                }
                HorizontalDivider()
                AccountSection(onOpenAuth, onOpenConflicts, viewModel::formatTime)
                HorizontalDivider()
                GroupLabel("Tentang")
                SettingRow("Zona waktu tampilan", state.timeZoneId)
                SettingRow("Versi", AppConfig.appVersion)
            }
        }
    }
}

@Composable
private fun SettingRow(label: String, value: String) {
    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
        Text(label, style = MaterialTheme.typography.bodyLarge)
        Text(value, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}
